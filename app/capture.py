"""Control de la captura OBD-II desde el dashboard (solo Linux/RPi).

Lanza ``scripts/start_capture.sh`` como proceso hijo; el script hace el
bind RFCOMM y ejecuta ``python -m src.main`` del capturador. El botón de
la UI solo necesita ``start()``, ``stop()`` e ``is_running`` — la salida
del capturador se guarda en ``data/capture.log`` y ``tail_log()`` la
muestra en pantalla.
"""

import json
import logging
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from app.repository import DEFAULT_LOCAL_MIRROR

logger = logging.getLogger(__name__)

_DASH_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _DASH_ROOT / "scripts" / "start_capture.sh"
_LOG = _DASH_ROOT / "data" / "capture.log"

# Archivo de control junto al JSONL: el capturador lo relee en cada
# ciclo para cambiar los PIDs sin reiniciar el proceso.
_CONTROL_NAME = "pids_select.json"

# Config compartida entre sesiones web (dispositivo elegido, etc.).
_CFG_NAME = "capture_cfg.json"


class CaptureController:
    """Arranca/detiene la captura del capturador como proceso hijo."""

    def __init__(self,
                 capture_dir: str | None = None,
                 capture_venv: str | None = None,
                 elm_mac: str | None = None,
                 emu_mac: str | None = None,
                 data_file: Path | None = None):
        self._env_overrides = {
            "CAPTURE_DIR": capture_dir,
            "CAPTURE_VENV": capture_venv,
            "OBD_ELM_MAC": elm_mac,
            "OBD_EMU_MAC": emu_mac,
        }
        self._data_file = data_file or DEFAULT_LOCAL_MIRROR
        self._control_file = self._data_file.parent / _CONTROL_NAME
        self._cfg_file = self._data_file.parent / _CFG_NAME
        self._proc: subprocess.Popen | None = None
        self._log_fh = None

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------
    @staticmethod
    def _capture_pid() -> int | None:
        """PID de un capturador vivo aunque esta sesión no lo haya
        lanzado (otro cliente web, arranque manual o proceso que
        sobrevivió a un dashboard reiniciado)."""
        if not shutil.which("pgrep"):
            return None
        try:
            r = subprocess.run(
                ["pgrep", "-f", "python.*-m src.main"],
                capture_output=True, text=True, timeout=3)
        except Exception:
            return None
        if r.returncode != 0 or not r.stdout.split():
            return None
        try:
            return int(r.stdout.split()[0])
        except ValueError:
            return None

    @property
    def is_running(self) -> bool:
        """True si hay captura corriendo (propia o de otro cliente)."""
        return self.pid is not None

    @property
    def pid(self) -> int | None:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc.pid
        return self._capture_pid()

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def start(self, device: str = "elm") -> bool:
        """
        Lanza la captura. ``device`` es 'elm' (ELM327 real) o
        'emulator' (emulador OBD). Devuelve False si ya corría o no se
        pudo lanzar.
        """
        if self.is_running:
            logger.warning("La captura ya está corriendo (pid %d).",
                           self._proc.pid)
            return False
        if not _SCRIPT.exists():
            logger.error("No existe el script %s", _SCRIPT)
            return False

        env = os.environ.copy()
        env.update({k: v for k, v in self._env_overrides.items() if v})

        _LOG.parent.mkdir(parents=True, exist_ok=True)
        self._log_fh = _LOG.open("a", encoding="utf-8")
        self._log_fh.write(f"\n===== inicio captura ({device}) =====\n")
        self._log_fh.flush()

        try:
            self._proc = subprocess.Popen(
                ["bash", str(_SCRIPT), device],
                stdout=self._log_fh,
                stderr=subprocess.STDOUT,
                env=env,
                cwd=str(_DASH_ROOT),
                start_new_session=True,  # grupo propio: stop() mata el árbol
            )
        except OSError as exc:
            logger.error("No se pudo lanzar start_capture.sh: %s", exc)
            self._close_log()
            return False

        logger.info("Captura lanzada (pid %d, log en %s).",
                    self._proc.pid, _LOG)
        return True

    def stop(self) -> None:
        """Detiene la captura y libera el rfcomm.

        Mata tanto el hijo de esta sesión como cualquier capturador
        externo (otro cliente web o arranque manual): el botón
        "Detener" debe funcionar desde cualquier cliente."""
        if self._proc is not None:
            if self._proc.poll() is None:
                try:
                    os.killpg(self._proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self._proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    logger.warning(
                        "La captura no murió con SIGTERM; SIGKILL.")
                    try:
                        os.killpg(self._proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            self._proc = None
            self._close_log()
        # Capturadores ajenos a esta sesión (multi-cliente web).
        if shutil.which("pkill"):
            for pat in ("python.*-m src.main", "start_capture.sh"):
                subprocess.run(["pkill", "-f", pat],
                               capture_output=True, check=False)
        # Libera el bind RFCOMM para la próxima captura.
        subprocess.run(["sudo", "-n", "rfcomm", "release", "all"],
                       capture_output=True, check=False)
        logger.info("Captura detenida.")

    # ------------------------------------------------------------------
    # Datos: limpiar JSONL + selección de PIDs
    # ------------------------------------------------------------------
    def clear_data(self) -> int:
        """
        Trunca el JSONL de lecturas. El capturador abre el archivo en
        modo append por escritura, así que sigue escribiendo sin
        problema tras el truncado.

        Returns:
            bytes que tenía el archivo antes de vaciarlo.
        """
        try:
            size = self._data_file.stat().st_size
            self._data_file.write_text("")
        except OSError as exc:
            logger.error("No se pudo limpiar %s: %s", self._data_file, exc)
            return 0
        logger.info("JSONL limpiado: %s (%d bytes)", self._data_file, size)
        # Marca de limpieza para que TODAS las sesiones web vacíen su
        # vista — más fiable que vigilar el tamaño del archivo (con la
        # captura corriendo el buffer puede rellenarlo antes del tick
        # de sincronía y el "encogimiento" nunca se detecta).
        cfg = self._read_cfg()
        cfg["cleared_at"] = time.time()
        self._write_cfg(cfg)
        return size

    def set_wanted_pids(self, pids: list[str] | None) -> None:
        """
        Escribe data/pids_select.json con los PIDs a capturar. El
        capturador lo relee cada ciclo y aplica el cambio en caliente.
        None = quitar la selección (ciclo completo).
        """
        try:
            if pids:
                self._control_file.write_text(
                    json.dumps(list(pids)), encoding="utf-8")
                logger.info("pids_select.json -> %s", pids)
            else:
                self._control_file.unlink(missing_ok=True)
                logger.info("pids_select.json eliminado (ciclo completo).")
        except OSError as exc:
            logger.error("No se pudo escribir %s: %s",
                         self._control_file, exc)

    def wanted_pids(self) -> list[str] | None:
        """Selección activa leída del archivo de control (None si no hay)."""
        try:
            names = json.loads(self._control_file.read_text(
                encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return names if isinstance(names, list) and names else None

    # ------------------------------------------------------------------
    # Config compartida entre clientes web
    # ------------------------------------------------------------------
    def _read_cfg(self) -> dict:
        try:
            raw = json.loads(self._cfg_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _write_cfg(self, cfg: dict) -> None:
        try:
            self._cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
        except OSError as exc:
            logger.error("No se pudo escribir %s: %s",
                         self._cfg_file, exc)

    def set_device(self, device: str) -> None:
        """Dispositivo elegido ('elm'/'emulator'): se guarda en
        capture_cfg.json para que el dropdown se vea igual en todas
        las sesiones."""
        cfg = self._read_cfg()
        cfg["device"] = device
        self._write_cfg(cfg)

    def device(self) -> str | None:
        """Dispositivo compartido leído del cfg (None si no hay)."""
        dev = self._read_cfg().get("device")
        return dev if isinstance(dev, str) and dev else None

    def cleared_at(self) -> float | None:
        """Timestamp de la última limpieza del JSONL (None si nunca)."""
        ts = self._read_cfg().get("cleared_at")
        return ts if isinstance(ts, (int, float)) else None

    # ------------------------------------------------------------------
    # Log
    # ------------------------------------------------------------------
    @staticmethod
    def tail_log(n: int = 12) -> str:
        """Últimas n líneas del log del capturador (o '' si no hay)."""
        try:
            lines = _LOG.read_text(
                encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return ""
        return "\n".join(lines[-n:])

    def _close_log(self) -> None:
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            finally:
                self._log_fh = None
