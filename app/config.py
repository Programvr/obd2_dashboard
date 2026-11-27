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
    vehicle_id: str | None
    poll_seconds: float
    local_data_file: Path | None  # None = DEFAULT_LOCAL_MIRROR del repo


def load_settings() -> Settings:
    load_dotenv(_ENV_PATH)
    local = os.getenv("LOCAL_DATA_FILE", "").strip()
    return Settings(
        vehicle_id=os.getenv("VEHICLE_ID", "").strip() or None,
        poll_seconds=float(os.getenv("POLL_SECONDS", "1")),
        local_data_file=Path(local) if local else None,
    )
