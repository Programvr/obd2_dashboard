"""
Carga de configuración desde .env (mismas variables que el capturador).
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


@dataclass
class Settings:
    mongo_uri: str | None      # None = leer solo el JSONL local
    mongo_db_name: str
    mongo_collection: str
    vehicle_id: str | None
    poll_seconds: float
    local_data_file: Path | None  # None = DEFAULT_LOCAL_MIRROR del repo


def load_settings() -> Settings:
    load_dotenv(_ENV_PATH)
    uri = os.getenv("MONGO_URI", "").strip() or None
    if uri and "xxxxx" in uri:  # plantilla sin editar = modo local
        uri = None
    local = os.getenv("LOCAL_DATA_FILE", "").strip()
    return Settings(
        mongo_uri=uri,
        mongo_db_name=os.getenv("MONGO_DB_NAME", "obd2_data"),
        mongo_collection=os.getenv("MONGO_COLLECTION", "readings"),
        vehicle_id=os.getenv("VEHICLE_ID", "").strip() or None,
        poll_seconds=float(os.getenv("POLL_SECONDS", "1")),
        local_data_file=Path(local) if local else None,
    )
