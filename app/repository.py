"""
Capa de datos: lecturas OBD-II desde el espejo local (JSONL).

Los documentos los escribe captura_datos_mazda_bt50 con la forma:
    {
        "timestamp": datetime (UTC naive),
        "session_id": str,
        "vehicle_id": str,
        "readings": {"rpm": 845.75, "elm_voltage": 14.0, ...},
        "units":    {"rpm": "revolutions_per_minute", ...},
    }
"""

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

# Espejo local que escribe el capturador OBD-II: cada lectura va a este
# archivo JSONL. Es la única fuente de datos del dashboard. Se resuelve
# como repo hermano (C:\Repositorio_code\... en PC, ~/mazdabt50/... en
# la Raspberry Pi); LOCAL_DATA_FILE en .env puede sobreescribirlo.
DEFAULT_LOCAL_MIRROR = (
    Path(__file__).resolve().parents[2]
    / "captura_datos_mazda_bt50" / "data" / "readings_local.jsonl")


class ReadingsRepository:
    """Consultas de solo-lectura sobre las lecturas OBD-II."""

    def __init__(self, vehicle_id: str | None = None,
                 local_file: Path | None = None):
        self._local_mirror = local_file or DEFAULT_LOCAL_MIRROR
        self._vehicle_id = vehicle_id
        logger.info("Leyendo el espejo local %s", self._local_mirror)

    def ping(self) -> bool:
        return self._local_mirror.exists()

    @staticmethod
    def _parse_line(line: str) -> dict | None:
        try:
            d = json.loads(line)
            ts = d.get("timestamp")
            if isinstance(ts, str):
                d["timestamp"] = datetime.fromisoformat(ts)
            return d
        except ValueError:
            return None

    def _local_docs(self) -> list[dict]:
        """Todos los documentos del espejo local (más reciente al final)."""
        docs: list[dict] = []
        if not self._local_mirror.exists():
            return docs
        with self._local_mirror.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                d = self._parse_line(line)
                if d is not None:
                    docs.append(d)
        if self._vehicle_id:
            docs = [d for d in docs
                    if d.get("vehicle_id") == self._vehicle_id]
        return docs

    @staticmethod
    def _sort_key(d: dict) -> datetime:
        t = d.get("timestamp")
        if isinstance(t, datetime):
            return t.replace(tzinfo=None)
        return datetime.min

    def _tail_line(self, block: int = 65536) -> str | None:
        """Última línea JSON parseable del espejo.

        Lee solo los últimos `block` bytes (64 KB por defecto) en vez de
        recorrer el archivo completo en cada poll. Si la última línea
        llega cortada por una escritura a medias, retrocede a la
        anterior completa.
        """
        try:
            size = self._local_mirror.stat().st_size
            if size == 0:
                return None
            with self._local_mirror.open("rb") as fh:
                fh.seek(max(0, size - block))
                tail = fh.read()
        except OSError:
            return None
        lines = tail.split(b"\n")
        # La primera línea del bloque puede estar cortada: se omite si
        # el seek no empezó en 0.
        if size > block and lines:
            lines = lines[1:]
        for raw in reversed(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
        return None

    def _local_latest(self) -> dict | None:
        """Último doc del espejo leyendo solo la cola del archivo."""
        if not self._local_mirror.exists():
            return None
        last = self._tail_line()
        doc = self._parse_line(last) if last else None
        if doc and self._vehicle_id and \
                doc.get("vehicle_id") != self._vehicle_id:
            docs = self._local_docs()
            return max(docs, key=self._sort_key) if docs else None
        return doc

    def _local_tail_docs(self, limit: int) -> list[dict]:
        """Últimos `limit` docs leyendo el archivo desde el final.

        Dobla la ventana de bytes hasta reunir suficientes líneas —
        evita escanear un JSONL grande solo para ver lo más reciente
        (arranque y apertura de History mucho más rápidos en la Pi).
        """
        try:
            size = self._local_mirror.stat().st_size
        except OSError:
            return []
        if size == 0:
            return []
        window = 1 << 18  # 256 KB
        while True:
            start = max(0, size - window)
            with self._local_mirror.open("rb") as fh:
                fh.seek(start)
                raw = fh.read()
            lines = raw.split(b"\n")
            if start > 0:
                lines = lines[1:]  # posible línea cortada
            lines = [l for l in lines if l.strip()]
            if len(lines) >= limit or start == 0:
                break
            window *= 2
        docs = []
        for l in lines[-limit:]:
            d = self._parse_line(l.decode("utf-8", "replace"))
            if d is not None:
                docs.append(d)
        return docs

    def _local_history(self, minutes: int | None,
                       limit: int) -> list[dict]:
        # "Últimas N lecturas" sin filtro de vehículo: cola del archivo.
        if minutes is None and not self._vehicle_id:
            return self._local_tail_docs(limit)
        docs = self._local_docs()
        docs.sort(key=self._sort_key)
        if minutes is not None:
            cutoff = datetime.utcnow() - timedelta(minutes=minutes)
            docs = [d for d in docs if self._sort_key(d) >= cutoff]
        return docs[-limit:]

    # ------------------------------------------------------------------
    # Consultas
    # ------------------------------------------------------------------
    def get_latest(self) -> dict | None:
        """Documento más reciente (la lectura 'en tiempo real')."""
        return self._local_latest()

    def get_history(self, minutes: int | None = None,
                    limit: int = 2000) -> list[dict]:
        """
        Lecturas históricas en orden cronológico.

        Args:
            minutes: ventana hacia atrás desde ahora. None = últimas `limit`.
            limit: tope de documentos para no cargar demasiado al móvil.
        """
        return self._local_history(minutes, limit)

    @staticmethod
    def numeric_pids(docs: list[dict]) -> list[str]:
        """PIDs que tienen valores numéricos en los documentos dados."""
        pids: set[str] = set()
        for d in docs:
            for k, v in (d.get("readings") or {}).items():
                if isinstance(v, (int, float)):
                    pids.add(k)
        return sorted(pids)

    @staticmethod
    def series(docs: list[dict], pid: str) -> tuple[list, list]:
        """
        Serie temporal de un PID.

        Returns:
            (timestamps, valores) paralelos — solo puntos donde el PID
            existe y es numérico.
        """
        ts, vals = [], []
        for d in docs:
            v = (d.get("readings") or {}).get(pid)
            t = d.get("timestamp")
            if isinstance(v, (int, float)) and isinstance(t, datetime):
                ts.append(t)
                vals.append(float(v))
        return ts, vals

    def close(self) -> None:
        """Sin conexiones que cerrar: el espejo se abre por lectura."""
