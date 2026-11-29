"""
Mazda BT-50 — live gauge dashboard (Flet app).

Run:  flet run app/main.py      (from the project root)

Single view: one gauge per captured numeric PID, refreshed every
POLL_SECONDS. Reads the JSONL written by captura_datos_mazda_bt50
(data/readings_local.jsonl).
"""

import asyncio
import logging
import os
import socket
import sys
import time
from pathlib import Path

import flet as ft

# Permite ejecutar como script suelto: python app/main.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.capture import CaptureController         # noqa: E402
from app.config import load_settings              # noqa: E402
from app.pid_list import ALL_PIDS                 # noqa: E402
from app.repository import ReadingsRepository     # noqa: E402
from app.views.history import HistoryView         # noqa: E402
from app.views.realtime import RealtimeView       # noqa: E402

logger = logging.getLogger(__name__)

# PIDs seleccionados por defecto al abrir el dashboard: los 8 usados
# para comparar la telemetría contra la simulación FMU.
_DEFAULT_PIDS = [
    "accelerator_pos_d", "coolant_temp", "engine_load",
    "fuel_rail_pressure_direct", "intake_pressure", "intake_temp",
    "maf", "rpm",
]
_MAX_PIDS = 8

# Segundos que se espera la primera lectura de un PID seleccionado
# con la captura corriendo; si no llega dato (sensor no presente en
# este motor / ELM327 sin respuesta) se quita de la selección solo.
# 20 s ≈ 2 ciclos de escaneo (~8 s/ciclo): 5 s NO sería prudente —
# quitaría PIDs sanos antes de su primera lectura.
_NO_DATA_GRACE = 20.0

_DASH_PORT = int(os.environ.get("DASH_PORT", "8550"))


def _lan_ip() -> str:
    """IP de la LAN de la Pi (la que los clientes usan para entrar)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def main(page: ft.Page):
    page.title = "Mazda BT-50 — Live Dashboard"
    page.theme_mode = ft.ThemeMode.DARK
    page.padding = ft.padding.symmetric(horizontal=16, vertical=8)
    page.scroll = None

    try:
        settings = load_settings()
    except ValueError as exc:
        page.add(ft.Text(str(exc), color=ft.Colors.RED_400))
        return

    repo = ReadingsRepository(
        vehicle_id=settings.vehicle_id,
        local_file=settings.local_data_file,
    )

    # --- Botón de captura (RFi/Linux): lanza scripts/start_capture.sh ---
    controller = CaptureController(
        capture_dir=settings.capture_dir,
        capture_venv=settings.capture_venv,
        elm_mac=settings.elm_mac,
        emu_mac=settings.emu_mac,
        data_file=settings.local_data_file,
    )

    # Selección de PIDs compartida: la edita el diálogo, el capturador
    # la lee vía pids_select.json y la vista Live filtra las tarjetas.
    # Si quedó una selección de la corrida anterior, se conserva.
    selected_pids: list[str] = list(
        controller.wanted_pids() or _DEFAULT_PIDS)

    def visible_pids() -> set[str] | None:
        return set(selected_pids) if selected_pids else None

    def _on_device_change(e) -> None:
        # Persiste la elección (capture_cfg.json junto al JSONL) para
        # que el dropdown se vea igual en todas las sesiones web.
        controller.set_device(device_dd.value)

    device_dd = ft.Dropdown(
        value=controller.device() or "elm",
        width=170,
        dense=True,
        options=[
            ft.dropdown.Option("elm", "Real ELM327"),
            ft.dropdown.Option("emulator", "Emulator"),
        ],
        on_change=_on_device_change,
    )
    status_txt = ft.Text("Capture stopped",
                         color=ft.Colors.GREY_400, size=12)
    ip_txt = ft.Text("", color=ft.Colors.GREY_500, size=11)

    def _notify(msg: str) -> None:
        """SnackBar corto (p.ej. PID sin dato auto-removido)."""
        try:
            page.open(ft.SnackBar(ft.Text(msg)))
        except Exception:
            pass
    log_txt = ft.Text("", size=10,
                      color=ft.Colors.GREY_500,
                      font_family="Consolas",
                      selectable=True)

    def _refresh_state() -> None:
        running = controller.is_running
        capture_btn.text = "Stop capture" if running \
            else "Start capture"
        capture_btn.icon = ft.Icons.STOP if running \
            else ft.Icons.PLAY_ARROW
        capture_btn.bgcolor = ft.Colors.RED_900 if running \
            else ft.Colors.GREEN_900
        device_dd.disabled = running
        status_txt.value = (
            f"Capturing (pid {controller.pid})"
            if running else "Capture stopped")
        status_txt.color = ft.Colors.GREEN_400 if running \
            else ft.Colors.GREY_400
        tail = controller.tail_log()
        log_txt.value = tail

    def _toggle(e) -> None:
        if controller.is_running:
            controller.stop()
        else:
            # La selección se escribe ANTES de arrancar: los primeros
            # ciclos ya consultan solo los PIDs elegidos.
            controller.set_wanted_pids(selected_pids)
            controller.set_device(device_dd.value)
            controller.start(device_dd.value)
        _refresh_state()
        page.update()

    def _refresh_log(e) -> None:
        _refresh_state()
        page.update()

    capture_btn = ft.ElevatedButton(
        "Start capture",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor=ft.Colors.GREEN_900,
        color=ft.Colors.WHITE,
        on_click=_toggle,
    )
    refresh_btn = ft.IconButton(
        icon=ft.Icons.REFRESH,
        tooltip="Refresh status / log",
        on_click=_refresh_log,
    )

    realtime_view = RealtimeView(
        repo, settings.poll_seconds,
        local_file=settings.local_data_file,
        visible_pids=visible_pids)
    history_view = HistoryView(repo, settings.poll_seconds)

    # --- Selector de PIDs (máx _MAX_PIDS) --------------------------------
    def _pid_options() -> list[str]:
        """Candidatos: todos los PIDs modo-01 + los vistos en el JSONL."""
        opts = set(ALL_PIDS)
        try:
            opts |= set(repo.numeric_pids(
                repo.get_history(None, 500)))
        except Exception:
            pass
        return sorted(opts)

    def _open_pids_dialog(e) -> None:
        checks: dict[str, ft.Checkbox] = {}
        count_txt = ft.Text(f"{len(selected_pids)}/{_MAX_PIDS}",
                            size=12, color=ft.Colors.GREY_400)

        def _on_check(ev) -> None:
            n = sum(1 for c in checks.values() if c.value)
            if n > _MAX_PIDS:
                ev.control.value = False
                n = _MAX_PIDS
            count_txt.value = f"{n}/{_MAX_PIDS}"
            count_txt.update()
            ev.control.update()

        col = ft.Column(scroll=ft.ScrollMode.AUTO, height=280,
                        spacing=2)
        for name in _pid_options():
            cb = ft.Checkbox(label=name,
                             value=name in selected_pids,
                             on_change=_on_check)
            checks[name] = cb
            col.controls.append(cb)

        def _apply(ev) -> None:
            sel = [n for n, c in checks.items() if c.value]
            if not sel:
                return  # exige al menos un PID
            selected_pids[:] = sel[:_MAX_PIDS]
            # En caliente: el capturador lo lee el próximo ciclo y la
            # vista Live filtra de inmediato.
            controller.set_wanted_pids(selected_pids)
            page.close(dlg)
            _refresh_state()
            page.update()

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("PIDs to capture"),
            content=ft.Column([count_txt, col], tight=True),
            actions=[
                ft.TextButton("Cancel",
                              on_click=lambda ev: page.close(dlg)),
                ft.ElevatedButton("Apply", on_click=_apply),
            ],
        )
        page.open(dlg)

    pids_btn = ft.ElevatedButton(
        "PIDs", icon=ft.Icons.TUNE,
        tooltip="Select PIDs to capture (max 8)",
        on_click=_open_pids_dialog)

    # --- Limpiar el JSONL de lecturas -------------------------------------
    def _open_clear_dialog(e) -> None:
        def _do_clear(ev) -> None:
            page.close(dlg)
            n = controller.clear_data()
            realtime_view.clear()
            status_txt.value = f"Data cleared ({n} bytes)"
            status_txt.color = ft.Colors.GREY_400
            _refresh_state()
            page.update()

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Clear data"),
            content=ft.Text(
                "This will empty the captured-readings file "
                "(readings_local.jsonl). Continue?"),
            actions=[
                ft.TextButton("Cancel",
                              on_click=lambda ev: page.close(dlg)),
                ft.ElevatedButton("Clear",
                                  bgcolor=ft.Colors.RED_900,
                                  color=ft.Colors.WHITE,
                                  on_click=_do_clear),
            ],
        )
        page.open(dlg)

    clear_btn = ft.ElevatedButton(
        "Clear data", icon=ft.Icons.DELETE_OUTLINE,
        tooltip="Empty readings_local.jsonl",
        on_click=_open_clear_dialog)

    # OJO: no se detiene la captura en on_disconnect — en modo web
    # cada cliente es una sesión y cerrar una pestaña no debe tumbar
    # el proceso compartido (para pararlo: botón Detener o el ícono
    # de escritorio "OBD2 Detener todo" / stop_all.sh).
    page.add(ft.Row([capture_btn, device_dd, refresh_btn, pids_btn,
                     clear_btn, status_txt],
                    alignment=ft.MainAxisAlignment.START,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER))
    # Fila propia para la IP: dentro del Row de botones quedaba
    # recortada por overflow en ventanas angostas (nunca se veía).
    page.add(ft.Row(
        [ft.Container(expand=True), ip_txt],
        alignment=ft.MainAxisAlignment.END,
        vertical_alignment=ft.CrossAxisAlignment.CENTER))

    def _on_tab_change(e) -> None:
        # Cada pestaña solo sondea mientras está visible: Live e
        # History pausan su polling cuando no las ves (ahorro real
        # en la Raspberry Pi). Al abrir Log se trae el final del log.
        idx = e.control.selected_index
        realtime_view.set_active(idx == 0)
        history_view.set_active(idx == 1)
        if idx == 2:
            log_txt.value = controller.tail_log(200)
            page.update()

    def _jsonl_size() -> int:
        # settings.local_data_file puede ser None en la Pi (sin
        # LOCAL_DATA_FILE en el env) → Path(None) lanzaba TypeError
        # (no lo atrapa OSError) y mataba el tick completo del sync
        # loop: la limpieza, la IP y el watchdog NUNCA corrían allí.
        # El repo ya resuelve el espejo local como respaldo.
        try:
            src = settings.local_data_file or repo._local_mirror
            return Path(src).stat().st_size
        except (OSError, TypeError):
            return -1

    async def _sync_loop():
        """Multi-cliente (web): reconcilia esta sesión con el estado
        real compartido — proceso capturador vivo, pids_select.json,
        dispositivo (capture_cfg.json) y limpieza del JSONL.
        Sin esto, lo que hace un cliente no se reflejaba en los demás."""
        last_running = object()
        last_sel_sig = object()
        last_device = object()
        last_size: int | None = None
        # Marca de limpieza actual: se toma como base para no vaciar
        # la vista por una limpieza hecha antes de abrir esta sesión.
        last_cleared = controller.cleared_at()
        logger.info("sync loop listo [build f8b1a82+] "
                    "(cleared_at=%s)", last_cleared)
        last_ip = object()
        # PID → deadline: seleccionado pero sin ninguna lectura aún.
        no_data_deadline: dict[str, float] = {}
        while True:
            try:
                # Consultas baratas (pgrep + JSONs pequeños): directas.
                running = controller.is_running
                if running != last_running:
                    last_running = running
                    _refresh_state()
                    if page:
                        page.update()
                sel = controller.wanted_pids()
                sig = sorted(sel) if sel else []
                if sig != last_sel_sig:
                    dropped = ([p for p in last_sel_sig if p not in sig]
                               if isinstance(last_sel_sig, list) else [])
                    last_sel_sig = sig
                    selected_pids[:] = sig
                    # Quitados en OTRA sesión por falta de dato: si
                    # este cliente también los tenía fichados, avisa.
                    for p in dropped:
                        if p in no_data_deadline:
                            del no_data_deadline[p]
                            _notify(f"No data from {p} — removed "
                                    f"from selection")
                dev = controller.device()
                if dev is not None and dev != last_device:
                    last_device = dev
                    if dev in ("elm", "emulator") \
                            and device_dd.value != dev:
                        device_dd.value = dev
                        if page:
                            page.update()
                # Limpieza hecha por otro cliente: la marca cleared_at
                # cambia (determinista) o el JSONL se encoge (respaldo
                # para limpiezas externas sin pasar por el dashboard).
                ts = controller.cleared_at()
                size = _jsonl_size()
                if (ts is not None and ts != last_cleared) or \
                        (last_size is not None and 0 <= size < last_size):
                    logger.info(
                        "Limpieza detectada en otra sesión "
                        "(cleared_at=%s, size=%s)", ts, size)
                    last_cleared = ts
                    realtime_view.clear()
                    status_txt.value = "Data cleared"
                    status_txt.color = ft.Colors.GREY_400
                    if page:
                        page.update()
                last_size = size

                # IP de la Pi arriba a la derecha (cambia si la WiFi
                # le asigna otra o si se queda sin LAN).
                ip = _lan_ip()
                if ip != last_ip:
                    last_ip = ip
                    ip_txt.value = ("No LAN" if ip == "127.0.0.1"
                                    else f"LAN  {ip}:{_DASH_PORT}")
                    if page:
                        page.update()

                # Watchdog: PID seleccionado que nunca da lectura
                # (sensor no presente en este motor / ELM327 no
                # responde) → tras _NO_DATA_GRACE se quita solo de la
                # selección y se avisa. Lee el último doc del JSONL
                # directo — independiente de qué pestaña esté
                # visible en este cliente.
                for p in list(no_data_deadline):
                    if p not in selected_pids:
                        del no_data_deadline[p]
                if running and selected_pids:
                    now = time.time()
                    latest = await asyncio.to_thread(repo.get_latest)
                    live_keys = set(
                        ((latest or {}).get("readings") or {}).keys())
                    for p in selected_pids:
                        if p in live_keys:
                            no_data_deadline.pop(p, None)
                        else:
                            no_data_deadline.setdefault(
                                p, now + _NO_DATA_GRACE)
                    expired = [p for p, dl in no_data_deadline.items()
                               if p in selected_pids and now >= dl]
                    if expired:
                        for p in expired:
                            no_data_deadline.pop(p, None)
                        selected_pids[:] = [
                            p for p in selected_pids if p not in expired]
                        controller.set_wanted_pids(selected_pids)
                        last_sel_sig = sorted(selected_pids)
                        logger.info("PIDs sin dato, des-seleccionados: "
                                    "%s", expired)
                        _notify("No data from " + ", ".join(expired)
                                + " — removed from selection")
                        if page:
                            page.update()
                elif not running:
                    no_data_deadline.clear()
            except Exception:
                # Antes era pass: un error en cualquier check
                # mataba el resto del tick (IP, watchdog…) sin
                # dejar rastro — se loguea para diagnosticar.
                logger.exception("sync loop tick falló")
            await asyncio.sleep(2)

    page.add(ft.Tabs(
        selected_index=0,
        expand=True,
        on_change=_on_tab_change,
        tabs=[
            ft.Tab(
                text="Live",
                icon=ft.Icons.SPEED,
                content=realtime_view,
            ),
            ft.Tab(
                text="History",
                icon=ft.Icons.TIMELINE,
                content=history_view,
            ),
            ft.Tab(
                text="Log",
                icon=ft.Icons.TERMINAL,
                content=ft.Column(
                    [log_txt],
                    scroll=ft.ScrollMode.AUTO,
                    expand=True),
            ),
        ],
    ))

    # Estado inicial correcto (p. ej. si ya hay captura corriendo de
    # otra sesión o de un arranque manual) + sincronía multi-cliente.
    # OJO: _refresh_state en try — si lanzaba, run_task nunca se
    # ejecutaba y el sync loop quedaba MUERTO sin rastro (la página
    # igual renderiza y los botones funcionan — falla silenciosa).
    try:
        _refresh_state()
    except Exception:
        logger.exception("refresh inicial falló")
    try:
        page.run_task(_sync_loop)
    except Exception:
        logger.exception("no se pudo lanzar el sync loop")
    else:
        logger.info("sync loop lanzado")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ft.app(target=main)
