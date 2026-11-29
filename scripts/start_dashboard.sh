#!/usr/bin/env bash
# Dashboard OBD-II en modo web: la Pi solo corre el backend Python y
# la UI se ve desde el navegador (PC: http://<ip-pi>:8550, o local).
#
# Pensado para lanzarse desde un acceso directo del escritorio: no
# abre terminal y deja la salida en data/dashboard.log.
#
#   bash scripts/start_dashboard.sh
#
# Variables opcionales:
#   VENV      ruta del venv          (default ~/mazdabt50/.venv)
#   DASH_PORT puerto del servidor    (default 8550)

set -u

DASH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${VENV:-$HOME/mazdabt50/.venv}"
PORT="${DASH_PORT:-8550}"
FLET_BIN="$VENV/bin/flet"

if [ ! -x "$FLET_BIN" ]; then
    echo "[dashboard] ERROR: no existe $FLET_BIN (revisa VENV)." >&2
    exit 1
fi

mkdir -p "$DASH_DIR/data"
cd "$DASH_DIR"

# exec + redirección: sin terminal la salida va al log.
exec "$FLET_BIN" run --web --port "$PORT" app/main.py \
    >> "$DASH_DIR/data/dashboard.log" 2>&1
