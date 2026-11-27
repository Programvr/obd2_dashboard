"""
Capa de datos: consultas a la colección de lecturas OBD-II en MongoDB.

Los documentos los escribe captura_datos_obd2 con la forma:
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
import time
from datetime import datetime, timedelta
from pathlib import Path

import dns.resolver
from pymongo import DESCENDING, MongoClient
from pymongo.errors import ConfigurationError, PyMongoError

logger = logging.getLogger(__name__)

# Espejo local que escribe el capturador OBD-II: cada lectura va a este
# archivo JSONL, así que equivale a la colección de Mongo. Es el modo
# principal cuando MONGO_URI está vacío.
DEFAULT_LOCAL_MIRROR = (
    Path(r"C:\Repositorio_code\captura_datos_mazda_bt50")
    / "data" / "readings_local.jsonl")

# Segundos entre reintentos a Atlas cuando está caído — evita que cada
# refresh pague ~10s de timeout mientras no hay internet.
_RETRY_SECONDS = 30.0


class ReadingsRepository:
    """Consultas de solo-lectura sobre las lecturas OBD-II."""

    def __init__(self, uri: str | None, db_name: str, collection_name: str,
                 vehicle_id: str | None = None,
                 local_file: Path | None = None):
        self._local_mirror = local_file or DEFAULT_LOCAL_MIRROR
        self._client = None
        self._collection = None
        if uri:
            try:
                self._client = MongoClient(
                    uri,
                    serverSelectionTimeoutMS=10_000,
                    connectTimeoutMS=10_000,
                    socketTimeoutMS=10_000,   # evita queries colgadas
                )
            except ConfigurationError:
                # DNS del sistema sin resolución de mongodb+srv: reintento
                # con DNS públicos (resolver por defecto de dnspython).
                dns.resolver.get_default_resolver().nameservers = [
                    "8.8.8.8", "1.1.1.1"]
                logger.warning(
                    "DNS del sistema no resolvió Atlas; usando DNS públicos.")
                self._client = MongoClient(
                    uri,
                    serverSelectionTimeoutMS=10_000,
                    connectTimeoutMS=10_000,
                    socketTimeoutMS=10_000,
                )
            self._collection = self._client[db_name][collection_name]
        else:
            logger.info("MONGO_URI vacío: leyendo solo el JSONL local %s",
                        self._local_mirror)
        self._vehicle_id = vehicle_id
        self._mongo_up = self._client is not None
        self._last_mongo_try = 0.0

    def _filter(self, extra: dict | None = None) -> dict:
        q: dict = dict(extra or {})
        if self._vehicle_id:
            q["vehicle_id"] = self._vehicle_id
        return q

    def ping(self) -> bool:
        if self._client is None:
            return self._local_mirror.exists()
        try:
            self._client.admin.command("ping")
            return True
        except PyMongoError as exc:
            logger.error("Sin conexión a MongoDB: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Fallback offline: espejo local
    # ------------------------------------------------------------------
    def _can_try_mongo(self) -> bool:
        if self._client is None:
            return False
        return (self._mongo_up
                or time.monotonic() - self._last_mongo_try >= _RETRY_SECONDS)

    def _mongo(self, fn):
        """Ejecuta fn() contra Atlas con retry acotado.

        Returns:
            (True, resultado) si Atlas respondió — incluido resultado
            None legítimo — o (False, None) si hay que usar el espejo.
        """
        if not self._can_try_mongo():
            return False, None
        self._last_mongo_try = time.monotonic()
        try:
            result = fn()
            if not self._mongo_up:
                logger.info("MongoDB volvió: dashboard lee de Atlas otra vez.")
            self._mongo_up = True
            return True, result
        except PyMongoError as exc:
            if self._mongo_up:
                logger.warning("Atlas caído — leyendo espejo local: %s", exc)
            self._mongo_up = False
            return False, None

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

    def _local_history(self, minutes: int | None,
                       limit: int) -> list[dict]:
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
        ok, doc = self._mongo(lambda: self._collection.find_one(
            self._filter(), sort=[("timestamp", DESCENDING)]))
        return doc if (ok and doc) else self._local_latest()

    def get_history(self, minutes: int | None = None,
                    limit: int = 2000) -> list[dict]:
        """
        Lecturas históricas en orden cronológico.

        Args:
            minutes: ventana hacia atrás desde ahora. None = últimas `limit`.
            limit: tope de documentos para no cargar demasiado al móvil.
        """
        def fetch():
            extra = {}
            if minutes is not None:
                extra["timestamp"] = {
                    "$gte": datetime.utcnow() - timedelta(minutes=minutes)}
            cursor = (self._collection
                      .find(self._filter(extra))
                      .sort("timestamp", DESCENDING)
                      .limit(limit))
            docs = list(cursor)
            docs.reverse()
            return docs

        ok, docs = self._mongo(fetch)
        return docs if (ok and docs) else self._local_history(minutes, limit)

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
        if self._client is not None:
            self._client.close()
