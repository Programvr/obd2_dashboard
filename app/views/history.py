"""
History view: one mini line-chart per captured PID — the same signals
that feed the FMU (obd.csv) — auto-refreshed as new readings land in
the JSONL mirror. No manual reload needed: every cycle appends the
newest document and redraws the curves.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import flet as ft

from app.pid_meta import display_name
from app.repository import ReadingsRepository

logger = logging.getLogger(__name__)

# Ventana -> (minutos | None = últimas N lecturas, tope de documentos).
_WINDOWS = {
    "15 min": (15, 2000),
    "1 hour": (60, 3000),
    "6 hours": (360, 5000),
    "24 hours": (1440, 8000),
    "Last 2000 readings": (None, 2000),
}
_DEFAULT_WINDOW = "Last 2000 readings"

# Máximo de puntos dibujados por curva (decimado si hay más): con ~8
# gráficas x 400 puntos el redibujado sigue siendo barato cada ~2 s.
_MAX_POINTS = 400

_CHART_COLORS = (
    ft.Colors.BLUE_400, ft.Colors.GREEN_400, ft.Colors.ORANGE_400,
    ft.Colors.PURPLE_400, ft.Colors.CYAN_400, ft.Colors.RED_400,
    ft.Colors.AMBER_400, ft.Colors.PINK_300, ft.Colors.TEAL_400,
    ft.Colors.LIME_400,
)


class HistoryView(ft.Column):
    """Rejilla de mini-gráficas (una por PID) que se redibuja sola a
    medida que el capturador escribe lecturas nuevas en el espejo."""

    def __init__(self, repo: ReadingsRepository, poll_seconds: float = 1.0):
        super().__init__(expand=True, scroll=ft.ScrollMode.AUTO)
        self._repo = repo
        self._poll_seconds = poll_seconds
        self._docs: list[dict] = []
        self._loading = False
        self._polling = False
        # La pestaña arranca oculta (Flet monta todas las tabs al
        # inicio): no sondea el archivo ni redibuja hasta que el
        # usuario la abra — en la Pi ese trabajo ocioso se nota.
        self._active = False
        # Una tarjeta por PID: gráfica + título (nombre + último valor).
        self._charts: dict[str, ft.LineChart] = {}
        self._titles: dict[str, ft.Text] = {}
        self._colors: dict[str, str] = {}
        # Timestamp del doc más reciente incorporado: evita duplicar
        # lecturas al sondear el archivo.
        self._last_ts: datetime | None = None

        self._window = ft.Dropdown(
            label="Window",
            value=_DEFAULT_WINDOW,
            options=[ft.dropdown.Option(label) for label in _WINDOWS],
            on_change=self._on_window_change,
            width=200,
            dense=True,
        )
        self._refresh_btn = ft.IconButton(
            icon=ft.Icons.REFRESH, icon_size=18,
            tooltip="Force refresh",
            on_click=self._on_refresh,
        )
        self._hint = ft.Text("Loading history...",
                             color=ft.Colors.GREY_500)
        self._grid = ft.Row(wrap=True, spacing=10, run_spacing=10)

        self.controls = [
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.TIMELINE,
                                color=ft.Colors.BLUE_400),
                        ft.Text("History", size=18,
                                weight=ft.FontWeight.BOLD),
                        ft.Container(expand=True),
                        self._hint,
                        self._refresh_btn,
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=ft.padding.only(top=4, bottom=10),
            ),
            ft.Row(controls=[self._window], wrap=True, spacing=10),
            self._grid,
        ]

    # ------------------------------------------------------------------
    # Polling: se auto-actualiza con cada lectura nueva del JSONL
    # ------------------------------------------------------------------
    def did_mount(self):
        if not self._polling:
            self._polling = True
            self.page.run_task(self._poll_loop)

    def will_unmount(self):
        self._polling = False

    def set_active(self, active: bool):
        """Pestaña visible u oculta: al abrirla se recarga la ventana
        para ponerse al día; oculta no gasta CPU ni lecturas."""
        if active and not self._active and self.page:
            self.page.run_task(self._load_window)
        self._active = active

    def _on_window_change(self, _e):
        if self.page:
            self.page.run_task(self._load_window)

    def _on_refresh(self, _e):
        if self.page:
            self.page.run_task(self._load_window)

    async def _poll_loop(self):
        """Carga la ventana inicial y luego vigila el archivo: cada
        lectura nueva se agrega a las curvas sin recargar todo.
        Con la pestaña oculta el loop duerme sin tocar el archivo."""
        if self._active:
            await self._load_window()
        while self._polling:
            await asyncio.sleep(self._poll_seconds)
            if not self._active:
                continue
            try:
                doc = await asyncio.to_thread(self._repo.get_latest)
            except Exception as exc:
                logger.warning("Fallo leyendo última lectura: %s", exc)
                continue
            if self._append_doc(doc):
                self._rebuild_charts()
                if self.page:
                    try:
                        self.update()
                    except Exception:
                        pass

    def _append_doc(self, doc: dict | None) -> bool:
        """Agrega el doc si es más nuevo que el último conocido. True si
        cambió algo y hay que redibujar."""
        if not doc:
            return False
        ts = doc.get("timestamp")
        if not isinstance(ts, datetime):
            return False
        ts = ts.replace(tzinfo=timezone.utc)
        if self._last_ts is not None and ts < self._last_ts:
            # El JSONL retrocedió (limpieza de datos en cualquier
            # cliente): la ventana vieja ya no existe.
            self._docs = []
            self._last_ts = None
        if self._last_ts is not None and ts <= self._last_ts:
            return False
        self._docs.append(doc)
        self._last_ts = ts

        # Recorte por la ventana elegida (tiempo o conteo) para que la
        # memoria no crezca sin límite en sesiones largas.
        minutes, limit = _WINDOWS[self._window.value]
        if minutes is not None:
            cutoff = (datetime.now(timezone.utc)
                      - timedelta(minutes=minutes))
            self._docs = [
                d for d in self._docs
                if isinstance(d.get("timestamp"), datetime)
                and d["timestamp"].replace(
                    tzinfo=timezone.utc) >= cutoff]
        if len(self._docs) > limit:
            self._docs = self._docs[-limit:]

        self._hint.value = f"{len(self._docs)} readings · live"
        # PIDs que aparezcan por primera vez (p.ej. tras reconexión del
        # escáner o cambio de OBD_ONLY_PIDS) ganan su tarjeta al vuelo.
        for pid in self._repo.numeric_pids([doc]):
            if pid not in self._charts:
                self._add_card(pid)
        return True

    async def _load_window(self):
        """Recarga completa de la ventana (arranque, cambio de ventana
        o refresh manual)."""
        if self._loading:
            return
        self._loading = True
        self._hint.value = "Loading history..."
        try:
            if self.page:
                self.update()
        except Exception:
            pass
        try:
            minutes, limit = _WINDOWS[self._window.value]
            docs = await asyncio.to_thread(
                self._repo.get_history, minutes, limit)
        except Exception as exc:
            logger.warning("Fallo cargando historial: %s", exc)
            docs = []
        self._loading = False
        self._docs = docs

        self._last_ts = None
        for d in docs:
            ts = d.get("timestamp")
            if isinstance(ts, datetime):
                ts = ts.replace(tzinfo=timezone.utc)
                if self._last_ts is None or ts > self._last_ts:
                    self._last_ts = ts

        # Rehace las tarjetas según los PIDs presentes en la ventana.
        self._charts.clear()
        self._titles.clear()
        self._colors.clear()
        self._grid.controls.clear()
        for pid in self._repo.numeric_pids(docs):
            self._add_card(pid)

        self._hint.value = (f"{len(docs)} readings · live"
                            if docs else "No readings in that window.")
        self._rebuild_charts()
        if self.page:
            try:
                self.update()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Tarjetas y gráficas
    # ------------------------------------------------------------------
    def _add_card(self, pid: str):
        """Crea la tarjeta (título + mini-gráfica) de un PID."""
        title = ft.Text(display_name(pid), size=12,
                        weight=ft.FontWeight.BOLD)
        chart = ft.LineChart(
            data_series=[],
            min_y=0,
            max_y=1,
            expand=True,
            left_axis=ft.ChartAxis(labels_size=34),
            bottom_axis=ft.ChartAxis(labels_size=28),
            tooltip_bgcolor=ft.Colors.with_opacity(
                0.8, ft.Colors.BLUE_GREY_800),
        )
        card = ft.Container(
            content=ft.Column(
                controls=[title, chart],
                spacing=2,
                tight=True,
                expand=True,
            ),
            width=360,
            height=170,
            padding=8,
            border=ft.border.all(
                1, ft.Colors.with_opacity(0.15, ft.Colors.WHITE)),
            border_radius=10,
        )
        self._charts[pid] = chart
        self._titles[pid] = title
        self._colors[pid] = _CHART_COLORS[
            len(self._colors) % len(_CHART_COLORS)]
        self._grid.controls.append(card)

    def _rebuild_charts(self):
        """Redibuja todas las curvas con los docs actuales (decimadas
        a _MAX_POINTS para mantener el redibujado barato)."""
        for pid, chart in self._charts.items():
            ts, vals = self._repo.series(self._docs, pid)
            if not vals:
                chart.data_series = []
                continue
            if len(vals) == 1:
                ts = ts + [ts[0]]
                vals = vals * 2

            # Decimado: conserva el último punto siempre (el valor vivo).
            step = max(1, len(vals) // _MAX_POINTS)
            idx = list(range(0, len(vals), step))
            if idx[-1] != len(vals) - 1:
                idx.append(len(vals) - 1)

            xs = [ts[i].replace(tzinfo=timezone.utc)
                  .astimezone().timestamp() for i in idx]
            ys = [vals[i] for i in idx]
            if xs[0] == xs[-1]:
                xs[-1] = xs[0] + 1
            lo, hi = min(ys), max(ys)
            pad = max((hi - lo) * 0.1, 1e-6)

            lab_step = max(1, len(xs) // 4)
            labels = [
                ft.ChartAxisLabel(
                    value=xs[i],
                    label=ft.Text(
                        ts[idx[i]].replace(tzinfo=timezone.utc)
                        .astimezone().strftime("%H:%M:%S"),
                        size=9),
                )
                for i in range(0, len(xs), lab_step)
            ]

            chart.data_series = [
                ft.LineChartData(
                    data_points=[ft.LineChartDataPoint(x, y)
                                 for x, y in zip(xs, ys)],
                    stroke_width=1.5,
                    color=self._colors[pid],
                    curved=False,
                ),
            ]
            chart.min_x = xs[0]
            chart.max_x = xs[-1]
            chart.min_y = lo - pad
            chart.max_y = hi + pad
            chart.bottom_axis.labels = labels

            # Eje Y: 5 etiquetas limpias, formato según el rango.
            y_lo, y_hi = chart.min_y, chart.max_y
            fmt = "{:.0f}" if (y_hi - y_lo) > 50 else "{:.1f}"
            interval = (y_hi - y_lo) / 4 or 1
            chart.left_axis = ft.ChartAxis(
                labels=[
                    ft.ChartAxisLabel(
                        value=y_lo + i * interval,
                        label=ft.Text(fmt.format(y_lo + i * interval),
                                      size=9),
                    )
                    for i in range(5)
                ],
                labels_interval=interval,
                labels_size=34,
            )
            self._titles[pid].value = (
                f"{display_name(pid)}  ·  {ys[-1]:g}")
