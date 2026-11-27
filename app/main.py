"""
Mazda BT-50 — live gauge dashboard (Flet app).

Run:  flet run app/main.py      (from the project root)

Single view: one gauge per captured numeric PID, refreshed every
POLL_SECONDS. Reads the JSONL written by captura_datos_mazda_bt50
(data/readings_local.jsonl) or MongoDB Atlas when MONGO_URI is set
in .env.
"""

import logging
import sys
from pathlib import Path

import flet as ft

# Permite ejecutar como script suelto: python app/main.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_settings              # noqa: E402
from app.repository import ReadingsRepository     # noqa: E402
from app.views.history import HistoryView         # noqa: E402
from app.views.realtime import RealtimeView       # noqa: E402

logger = logging.getLogger(__name__)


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
        uri=settings.mongo_uri,
        db_name=settings.mongo_db_name,
        collection_name=settings.mongo_collection,
        vehicle_id=settings.vehicle_id,
        local_file=settings.local_data_file,
    )

    page.add(ft.Tabs(
        selected_index=0,
        expand=True,
        tabs=[
            ft.Tab(
                text="Live",
                icon=ft.Icons.SPEED,
                content=RealtimeView(repo, settings.poll_seconds,
                                     local_file=settings.local_data_file),
            ),
            ft.Tab(
                text="History",
                icon=ft.Icons.TIMELINE,
                content=HistoryView(repo, settings.poll_seconds),
            ),
        ],
    ))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ft.app(target=main)
