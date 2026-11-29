"""
Live view: one gauge card per PID showing the most recent value.

Auto-refreshes every `poll_seconds` by reading the newest document
from the repository. While the capture runs, values update on their own.
"""

import asyncio
import csv
import functools
import logging
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import flet as ft

from app.pid_meta import meta_for
from app.repository import ReadingsRepository

logger = logging.getLogger(__name__)

# Orden preferido al mostrar las tarjetas (los PIDs más importantes primero)
_PID_PRIORITY = ("rpm", "speed", "engine_load", "coolant_temp",
                 "intake_pressure", "throttle_pos", "relative_throttle_pos",
                 "maf", "timing_advance", "short_fuel_trim_1",
                 "long_fuel_trim_1", "fuel_level", "ambient_air_temp",
                 "elm_voltage")

# Cuántos documentos recientes se consultan para descubrir variables y
# dibujar la mini-gráfica de cada tarjeta.
_RECENT_DOCS = 500

# Documentos máximos que se vuelcan al exportar (formato tabla para
# MATLAB / Python / Excel).
_EXPORT_DOCS = 5000

# Si el doc más reciente supera esta antigüedad (o la consulta falla),
# los relojes se marcan "congelados" pero conservan su último valor
# en vez de caer a cero. 2 min: las capturas lentas (~5-8s por ciclo
# con todos los PIDs) o pausas cortas no deben apagar el estado verde.
_STALE_SECONDS = 120.0

# Glitch típico del ELM327: un sensor reporta una caída de UN solo
# ciclo y vuelve (rpm 1331→680→1540, o →0→). Cualquier bajada mayor a
# _DIP_FRACTION del último valor se retiene un documento: si la
# siguiente lectura confirma el nivel bajo es real y se acepta (un
# ciclo de retraso); si rebota era glitch y nunca se mostró.
_DIP_FRACTION = 0.4

# Carpeta de salida del CSV exportado y del FMU generado. OJO: Flet
# resuelve el assets dir RELATIVO AL SCRIPT (app/main.py → app/assets),
# no al cwd — el log mostraba "assets_dir does not exist:
# …/obd2_dashboard/app/assets" → debe vivir bajo app/ para que
# /assets/… la sirva de verdad.
_EXPORTS_DIR = Path(__file__).resolve().parents[1] / "assets" \
    / "exports"

# Servidor HTTP propio para las descargas (puerto fijo): responde
# con Content-Disposition: attachment → el navegador guarda el
# archivo en Descargas del cliente en CUALQUIER SO, sin depender
# del mount /assets de Flet ni del MIME del archivo.
_DOWNLOAD_PORT = 8551
_dl_server_started = False


class _DownloadHandler(SimpleHTTPRequestHandler):
    """Sirve _EXPORTS_DIR forzando 'attachment' en cada respuesta."""

    def end_headers(self):
        self.send_header("Content-Disposition",
                         f'attachment; filename="'
                         f'{Path(self.path).name}"')
        super().end_headers()

    def log_message(self, *args):  # sin spam por request
        pass


def _lan_ip() -> str:
    """IP de la LAN de la Pi para construir la URL de descarga."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def _ensure_download_server() -> None:
    """Levanta el servidor de descargas una sola vez por proceso."""
    global _dl_server_started
    if _dl_server_started:
        return
    _dl_server_started = True
    try:
        srv = ThreadingHTTPServer(
            ("0.0.0.0", _DOWNLOAD_PORT),
            functools.partial(_DownloadHandler,
                              directory=str(_EXPORTS_DIR)))
    except OSError as exc:
        logger.warning("Download server no pudo iniciar: %s", exc)
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    logger.info("Download server en http://0.0.0.0:%d", _DOWNLOAD_PORT)

# Build del FMU: vive en el repo hermano obd2_simulacion (resuelve
# igual en PC y en la Raspberry Pi). El ejecutable preferido es un
# venv con grpcio/protobuf instalados — build_fmu.py lo registra en
# resources/launch.toml y el FMU lo necesita en runtime.
_BASE = Path(__file__).resolve().parents[3]
_SIM_DIR = _BASE / "obd2_simulacion"
_FMU_BUILD = _SIM_DIR / "build_fmu.py"
_FMU_PYTHON = next(
    (p for p in (
        _BASE / "captura_datos_mazda_bt50" / ".venv" / "Scripts" / "python.exe",
        _BASE / "captura_datos_mazda_bt50" / ".venv" / "bin" / "python",
        _SIM_DIR / ".venv" / "bin" / "python",
        _SIM_DIR / ".venv" / "Scripts" / "python.exe",
    ) if p.is_file()),
    Path(sys.executable),
)
_FMU_OUT = _FMU_BUILD.parent / "OBDReplay.fmu"
_FMU_TIMEOUT_S = 300


class RealtimeView(ft.Column):
    def __init__(self, repo: ReadingsRepository, poll_seconds: float,
                 local_file: Path | None = None,
                 visible_pids=None):
        super().__init__(expand=True, scroll=ft.ScrollMode.AUTO)
        self._repo = repo
        self._poll_seconds = poll_seconds
        self._local_file = local_file
        # Callable -> set[str] | None: PIDs que el usuario seleccionó
        # para capturar; cuando hay selección solo se muestran esas
        # tarjetas. None = mostrar todo lo que llegue.
        self._visible_pids = visible_pids
        self._polling = False
        self._refreshing = False
        self._exporting = False
        self._building_fmu = False
        # True mientras la consulta al repositorio esté fallando: la
        # vista sigue mostrando el último valor conocido (congelado).
        self._link_down = False
        # Estado persistente: último valor visto de cada PID y sus unidades.
        # Los PIDs aparecen apenas llegan al espejo y no desaparecen aunque
        # el documento más reciente no los contenga.
        self._values: dict = {}
        self._units: dict = {}
        self._last_doc: dict | None = None
        # Mínimo/máximo observado por PID: alimenta el rango automático
        # de los tacómetros que no tienen rango fijo en pid_meta.
        self._ranges: dict[str, list[float]] = {}
        # Caída sospechosa pendiente de confirmar por PID: un valor
        # que bajó >_DIP_FRACTION se guarda aquí un ciclo — si el
        # siguiente doc lo confirma se acepta; si rebota se descarta.
        self._pending_dip: dict[str, float] = {}

        # Referencias persistentes: status y tarjetas se actualizan en
        # sitio (mutar props) en vez de recrear el árbol cada tick —
        # clave para que la Raspberry Pi no se sienta lenta.
        self._status_icon = ft.Icon(ft.Icons.CIRCLE, size=12,
                                  color=ft.Colors.RED)
        self._status_txt = ft.Text("No data", size=13,
                                   color=ft.Colors.GREY_500)
        self._status = ft.Row(
            controls=[self._status_icon, self._status_txt],
            spacing=6,
        )
        self._refresh_btn = ft.IconButton(
            icon=ft.Icons.REFRESH, icon_size=18,
            tooltip="Force refresh",
            on_click=self._on_refresh,
        )
        self._export_btn = ft.IconButton(
            icon=ft.Icons.DOWNLOAD, icon_size=18,
            tooltip="Export data to CSV (Downloads)",
            on_click=self._on_export,
        )
        self._fmu_btn = ft.IconButton(
            icon=ft.Icons.BUILD, icon_size=18,
            tooltip="Build OBDReplay.fmu (obd2_simulacion -> Downloads)",
            on_click=self._on_fmu,
        )
        self._cards = ft.Row(wrap=True, spacing=10, run_spacing=10)
        # La pestaña solo sondea mientras está visible (Live arranca
        # activa). Las tarjetas se guardan por PID para actualizar
        # valores en sitio en vez de recrear controles cada tick.
        self._active = True
        self._card_refs: dict[str, dict] = {}
        self._card_names: tuple = ()
        self._last_sig = None
        self.controls = [
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.SPEED, color=ft.Colors.BLUE_400),
                        ft.Text("Live", size=18,
                                weight=ft.FontWeight.BOLD),
                        ft.Container(expand=True),
                        self._status,
                        self._refresh_btn,
                        self._export_btn,
                        self._fmu_btn,
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=ft.padding.only(top=4, bottom=10),
            ),
            self._cards,
        ]

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------
    def did_mount(self):
        if not self._polling:
            self._polling = True
            self.page.run_task(self._poll_loop)

    def will_unmount(self):
        self._polling = False

    def set_active(self, active: bool):
        """Pestaña visible u oculta: al volver se fuerza un refresh
        completo para resincronizar con el espejo."""
        if active and not self._active and self.page:
            self.page.run_task(self._force_refresh)
        self._active = active

    def _on_refresh(self, _e):
        """Botón ⟳: fuerza re-semilla + último doc, sin esperar al tick."""
        if not self._refreshing and self.page:
            self.page.run_task(self._force_refresh)

    async def _force_refresh(self):
        """Recarga los últimos documentos (descubre PIDs nuevos →
        tarjetas nuevas) y re-renderiza de inmediato."""
        self._refreshing = True
        self._refresh_btn.disabled = True
        try:
            if self.page:
                self.update()
        except Exception:
            pass
        try:
            docs = await asyncio.to_thread(
                self._repo.get_history, None, _RECENT_DOCS)
            for d in docs:
                self._merge(d)
            doc = await asyncio.to_thread(self._repo.get_latest)
            if doc:
                self._merge(doc)
        except Exception as exc:
            logger.warning("Fallo en actualización manual: %s", exc)
        try:
            self._render()
            if self.page:
                self.update()
        except Exception:
            logger.exception("Fallo renderizando la vista")
        self._refreshing = False
        self._refresh_btn.disabled = False
        try:
            if self.page:
                self.update()
        except Exception:
            pass

    def _on_export(self, _e):
        """Botón ⬇: vuelca las lecturas recientes a un CSV en exports/."""
        if not self._exporting and self.page:
            self.page.run_task(self._export_csv)

    async def _export_csv(self):
        """Exporta los últimos _EXPORT_DOCS documentos a CSV ancho
        (una columna por PID) — `readtable` en MATLAB lo lee directo."""
        self._exporting = True
        self._export_btn.disabled = True
        try:
            if self.page:
                self.update()
        except Exception:
            pass
        try:
            docs = await asyncio.to_thread(
                self._repo.get_history, None, _EXPORT_DOCS)
            path = await asyncio.to_thread(self._write_csv, docs)
            if path:
                self._download(path, len(docs))
                msg = None
            else:
                msg = "No numeric data to export."
        except Exception as exc:
            logger.exception("CSV export failed")
            msg = f"Export error: {exc}"
        self._exporting = False
        self._export_btn.disabled = False
        if msg:
            self._snack(msg)

    def _download(self, path: Path | None,
                  n_docs: int | None = None) -> None:
        """Diálogo con link de descarga servido por el web server
        (/assets/…). El click del usuario abre la URL → el archivo
        descarga en SU dispositivo, no en la Pi.

        launch_url automático no sirve aquí: el servidor responde
        fuera de la ventana de activación del click original (sobre
        todo tras el build del FMU) y el popup-blocker lo bloquea."""
        if path is None or not self.page:
            return
        _ensure_download_server()
        url = (f"http://{_lan_ip()}:{_DOWNLOAD_PORT}/"
               f"{quote(path.name)}")
        sub = (f"{n_docs} readings — click to download to this device"
               if n_docs else "Click to download to this device")
        try:
            dlg = ft.AlertDialog(
                modal=True,
                title=ft.Text("Download ready"),
                content=ft.ListTile(
                    leading=ft.Icon(ft.Icons.DOWNLOAD),
                    title=ft.Text(path.name, size=12),
                    subtitle=ft.Text(sub),
                    url=url,
                    url_target="_blank"),
                actions=[ft.TextButton(
                    "Close",
                    on_click=lambda ev: self.page.close(dlg))],
            )
            self.page.open(dlg)
        except Exception as exc:
            logger.warning("Download dialog failed: %s", exc)
            self._snack(f"Saved on Pi: {path}")

    def _snack(self, msg: str):
        """SnackBar con fallback para APIs antiguas de Flet."""
        if not self.page:
            return
        try:
            sb = ft.SnackBar(ft.Text(msg))
            self.page.open(sb)
        except Exception:
            # API antigua de Flet
            try:
                self.page.snack_bar = ft.SnackBar(ft.Text(msg))
                self.page.snack_bar.open = True
            except Exception:
                pass
        self.update()

    # ------------------------------------------------------------------
    # Botón FMU: lanza obd2_simulacion/build_fmu.py y copia el
    # OBDReplay.fmu resultante a Descargas.
    # ------------------------------------------------------------------
    def _on_fmu(self, _e):
        """Botón FMU: compila OBDReplay.fmu desde el espejo JSONL."""
        if not self._building_fmu and self.page:
            self.page.run_task(self._build_fmu)

    async def _build_fmu(self):
        self._building_fmu = True
        self._fmu_btn.disabled = True
        self.update()
        msg, dest = await asyncio.to_thread(self._run_fmu_build)
        self._building_fmu = False
        self._fmu_btn.disabled = False
        if dest is not None:
            self._download(dest)
        else:
            self._snack(msg)

    def _run_fmu_build(self) -> tuple[str, Path | None]:
        """Devuelve (mensaje, fmu generado o None)."""
        if not _FMU_BUILD.is_file():
            return f"Not found: {_FMU_BUILD}", None
        py = _FMU_PYTHON if _FMU_PYTHON.is_file() else Path(sys.executable)
        # Siempre se pasa --local: el default de build_fmu.py y un
        # LOCAL_DATA_FILE vacío podrían apuntar al proyecto equivocado.
        local = self._local_file or self._repo._local_mirror
        cmd = [str(py), str(_FMU_BUILD), "--source", "local",
               "--local", str(local)]
        try:
            r = subprocess.run(
                cmd, cwd=str(_FMU_BUILD.parent), capture_output=True,
                text=True, timeout=_FMU_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return f"FMU build timed out ({_FMU_TIMEOUT_S}s).", None
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip().splitlines()
            return ("FMU build failed: "
                    + (tail[-1] if tail else f"exit {r.returncode}"),
                    None)
        if not _FMU_OUT.is_file():
            return ("Build finished but OBDReplay.fmu was not produced.",
                    None)
        self._prune_exports()
        _EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        dest = _EXPORTS_DIR / "OBDReplay.fmu"
        shutil.copy(_FMU_OUT, dest)
        return "FMU generated — downloading OBDReplay.fmu", dest

    @staticmethod
    def _prune_exports() -> None:
        """Borra exports de más de 1 día (la carpeta es pública vía
        /assets y no debe crecer sin límite)."""
        try:
            cutoff = time.time() - 86400
            for f in _EXPORTS_DIR.glob("*"):
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
        except OSError:
            pass

    def _write_csv(self, docs: list[dict]) -> Path | None:
        """Escribe el CSV (timestamp + una columna por PID numérico)."""
        keys = self._repo.numeric_pids(docs)
        if not keys:
            return None
        cols = ([k for k in _PID_PRIORITY if k in keys]
                + [k for k in keys if k not in _PID_PRIORITY])
        self._prune_exports()
        out_dir = _EXPORTS_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"obd_{datetime.now():%Y%m%d_%H%M%S}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp", *cols])
            for d in docs:
                ts = d.get("timestamp")
                if not isinstance(ts, datetime):
                    continue
                r = d.get("readings") or {}
                w.writerow([ts.isoformat(sep=" "),
                            *[r.get(k, "") for k in cols]])
        return path

    def _merge(self, doc: dict):
        """Fusiona las lecturas de un documento al mapa de valores."""
        self._units.update(doc.get("units") or {})
        readings = doc.get("readings") or {}
        for name, v in readings.items():
            # Un documento que trae None o viene incompleto no puede
            # tumbar el último valor conocido de ese PID.
            if v is None:
                continue
            prev = self._values.get(name)
            is_num = (isinstance(v, (int, float))
                      and not isinstance(v, bool))
            has_num_prev = (isinstance(prev, (int, float))
                            and not isinstance(prev, bool))

            if is_num and has_num_prev and prev > 0:
                low_level = prev * (1.0 - _DIP_FRACTION)
                pend = self._pending_dip.get(name)
                if pend is not None:
                    del self._pending_dip[name]
                    if v <= low_level:
                        # El nivel bajo se confirmó: era una caída
                        # real — se acepta con un ciclo de retraso.
                        pass
                    # Si rebota (v > low_level) la caída pendiente
                    # era glitch: se descarta y v se procesa normal.
                elif v <= low_level:
                    # Bajada brusca de un solo ciclo: se retiene y
                    # se decide con la siguiente lectura.
                    self._pending_dip[name] = float(v)
                    continue

            self._values[name] = v
            if is_num:
                r = self._ranges.setdefault(name, [float(v), float(v)])
                r[0] = min(r[0], v)
                r[1] = max(r[1], v)
        self._last_doc = doc

    async def _poll_loop(self):
        # Semilla inicial (una sola consulta pesada): descubre los PIDs
        # que el último documento ya no contiene.
        try:
            docs = await asyncio.to_thread(
                self._repo.get_history, None, _RECENT_DOCS)
            for d in docs:
                self._merge(d)
        except Exception as exc:
            logger.warning("Fallo semilla inicial: %s", exc)

        # Loop ligero: 1 consulta indexada (último doc) por iteración.
        # Con la pestaña oculta no se consulta ni se renderiza nada.
        while self._polling:
            if not self._active:
                await asyncio.sleep(self._poll_seconds)
                continue
            try:
                doc = await asyncio.to_thread(self._repo.get_latest)
                if doc is None and self._last_doc is not None:
                    # JSONL vaciado o borrado (Clear data, captura
                    # detenida): resetea esta vista.
                    self._reset_state()
                elif doc:
                    # El doc más nuevo es más viejo que lo mostrado →
                    # el espejo retrocedió (Clear data con captura
                    # corriendo) → resetea y deja el tick vacío para
                    # que el otro cliente vea el "Waiting" igual que
                    # quien limpió.
                    last = self._last_doc
                    if (last
                            and isinstance(last.get("timestamp"),
                                           datetime)
                            and isinstance(doc.get("timestamp"),
                                           datetime)
                            and doc["timestamp"].replace(
                                tzinfo=timezone.utc)
                            < last["timestamp"].replace(
                                tzinfo=timezone.utc)):
                        self._reset_state()
                    else:
                        self._merge(doc)
            except Exception as exc:
                logger.warning("Fallo consultando datos: %s", exc)
                # Se conserva _last_doc: los relojes mantienen el último
                # valor conocido, solo se marca el enlace como caído.
                self._link_down = True
            else:
                self._link_down = False
            # Render protegido: un error aquí no puede matar el polling
            # (antes el task moría sin log → dashboard congelado hasta
            # cerrar y reabrir). Solo se update()a si _render cambió algo.
            try:
                if self._render() and self.page:
                    self.update()
            except Exception:
                logger.exception("Fallo renderizando la vista")
            await asyncio.sleep(self._poll_seconds)

    # ------------------------------------------------------------------
    # Render
    # ------------------------------------------------------------------
    def _render(self) -> bool:
        """Actualiza status y tarjetas. True si cambió algo (update())."""
        # Sin ningún valor visto todavía: única situación sin relojes.
        if not self._values:
            self._status_icon.color = ft.Colors.RED
            self._status_txt.value = "No data"
            self._status_txt.color = ft.Colors.GREY_500
            if self._card_names != ("_empty_",):
                self._cards.controls = [
                    ft.Text("Waiting for capture readings...",
                            color=ft.Colors.GREY_500)]
                self._card_names = ("_empty_",)
            return True

        doc = self._last_doc
        ts = doc.get("timestamp") if doc else None
        if ts:
            aware = ts.replace(tzinfo=timezone.utc)
            stamp = aware.astimezone().strftime("%H:%M:%S")
            age = (datetime.now(timezone.utc) - aware).total_seconds()
        else:
            stamp, age = "—", 0.0

        # Datos congelados: falló la consulta o el doc ya es viejo — se
        # conservan los relojes con su último valor, solo atenuados.
        stale = self._link_down or age > _STALE_SECONDS
        if stale:
            self._status_icon.color = ft.Colors.AMBER_400
            self._status_txt.value = (
                f"No new data — last reading {stamp}")
            self._status_txt.color = ft.Colors.AMBER_200
        else:
            self._status_icon.color = ft.Colors.GREEN_400
            self._status_txt.value = (
                f"Updated {stamp} · session "
                f"{doc.get('session_id', '?') if doc else '?'}")
            self._status_txt.color = ft.Colors.GREY_400

        self._cards.opacity = 0.45 if stale else 1.0
        numeric = [n for n, v in self._values.items()
                   if isinstance(v, (int, float)) and not isinstance(v, bool)]
        # Selección activa del selector de PIDs: el dashboard solo
        # muestra lo que el capturador está consultando ahora.
        visible = (self._visible_pids() if self._visible_pids else None)
        if visible is not None:
            numeric = [n for n in numeric if n in visible]
        names = sorted(
            numeric,
            key=lambda n: (_PID_PRIORITY.index(n)
                           if n in _PID_PRIORITY else len(_PID_PRIORITY), n))

        # Firma del estado: mismo doc + misma selección + mismo enlace
        # = nada que redibujar (se salta el update por completo).
        sig = (ts, stale, self._link_down, tuple(names))
        if sig == self._last_sig:
            return False
        self._last_sig = sig

        if tuple(names) != self._card_names:
            # Cambió el set de PIDs: se reconstruyen las tarjetas.
            self._card_refs.clear()
            self._cards.controls = (
                [self._card(n) for n in names]
                if names else [ft.Text("Empty reading",
                                       color=ft.Colors.GREY_500)])
            self._card_names = tuple(names)
        else:
            # Mismo set: solo se actualizan los valores en sitio.
            for n in names:
                self._update_card(n)
        return True

    def _reset_state(self) -> None:
        """Vacía valores y cache de tarjetas (limpieza del JSONL)."""
        self._values.clear()
        self._units.clear()
        self._ranges.clear()
        self._pending_dip.clear()
        self._last_doc = None
        self._card_refs.clear()
        self._card_names = ()
        self._last_sig = None

    def clear(self) -> None:
        """Vacía el estado mostrado (tras limpiar el JSONL de datos)."""
        self._reset_state()
        self._render()
        if self.page:
            self.update()

    def _card(self, name: str) -> ft.Control:
        """Tarjeta: nombre ES + ícono + tacómetro.

        Guarda las refs de los controles mutables en _card_refs para
        que los siguientes ticks solo muten propiedades (_update_card)
        en vez de reconstruir el árbol — mucho más barato en la Pi.
        """
        meta = meta_for(name)
        fill = ft.PieChartSection(value=0.02, color=ft.Colors.BLUE_400,
                                  radius=10, title="")
        rest = ft.PieChartSection(
            value=0.98,
            color=ft.Colors.with_opacity(
                0.20, ft.Colors.BLUE_GREY_400),
            radius=10, title="")
        val_txt = ft.Text("", size=16, weight=ft.FontWeight.BOLD,
                          no_wrap=True)
        unit_txt = ft.Text("", size=9, color=ft.Colors.GREY_400,
                           no_wrap=True)
        self._card_refs[name] = {
            "fill": fill, "rest": rest,
            "val": val_txt, "unit": unit_txt,
        }
        self._update_card(name)

        return ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Icon(getattr(ft.Icons, meta["icon"],
                                            ft.Icons.SHOW_CHART),
                                    size=13,
                                    color=ft.Colors.BLUE_300),
                            ft.Text(meta["en"].upper(), size=11,
                                    color=ft.Colors.GREY_400,
                                    no_wrap=True),
                        ],
                        spacing=6,
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                    ft.Stack(
                        controls=[
                            ft.PieChart(
                                sections=[fill, rest],
                                sections_space=0,
                                center_space_radius=38,
                                start_degree_offset=270,
                            ),
                            ft.Container(
                                content=ft.Column(
                                    controls=[val_txt, unit_txt],
                                    spacing=0,
                                    tight=True,
                                    horizontal_alignment=(
                                        ft.CrossAxisAlignment.CENTER),
                                ),
                                alignment=ft.alignment.center,
                                width=110, height=110,
                            ),
                        ],
                        width=110, height=110,
                    ),
                ],
                spacing=4,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            bgcolor=ft.Colors.BLUE_GREY_800,
            border_radius=12,
            padding=ft.padding.symmetric(horizontal=14, vertical=10),
            width=170,
        )

    def _update_card(self, name: str) -> None:
        """Actualiza en sitio valor, unidad y arco del tacómetro."""
        refs = self._card_refs.get(name)
        if not refs:
            return
        value = self._values.get(name)
        unit = self._units.get(name, "")
        meta = meta_for(name)
        text = (f"{value:.1f}" if isinstance(value, (int, float))
                else str(value))

        # Rango del tacómetro: fijo de pid_meta, o mínimo/máximo visto.
        if meta.get("max") is not None:
            lo, hi = meta["min"], meta["max"]
        else:
            lo, hi = self._ranges.get(name, [0.0, 1.0])
            if hi - lo < 1e-9:      # valor constante: rango de ±1
                lo, hi = lo - 1, hi + 1
        span = hi - lo
        pct = (min(max((value - lo) / span, 0.0), 1.0)
               if span and isinstance(value, (int, float)) else 0.0)
        pct = max(pct, 0.02)  # que el arco sea visible

        refs["fill"].value = pct
        refs["rest"].value = 1 - pct
        refs["val"].value = text
        refs["unit"].value = meta["unit"] or unit
