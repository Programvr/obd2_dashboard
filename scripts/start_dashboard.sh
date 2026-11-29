#!/usr/bin/env bash
# Dashboard OBD-II en modo web: la Pi solo corre el backend Python y
# la UI se ve en una ventana "app" del navegador (chromium --app =
# sin barra de pestañas ni direcciones, una sola ventana dedicada).
# También accesible desde el PC: http://<ip-pi>:8550
#
# Lanzable del escritorio: sin terminal, salida en data/dashboard.log.
# Si el servidor ya está corriendo, solo reabre la ventana.
#
# Variables opcionales:
#   VENV      ruta del venv        (default ~/mazdabt50/.venv)
#   DASH_PORT puerto del servidor  (default 8550)

set -u

DASH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${VENV:-$HOME/mazdabt50/.venv}"
PORT="${DASH_PORT:-8550}"
FLET_BIN="$VENV/bin/flet"
URL="http://127.0.0.1:$PORT"

up() { curl -sf -o /dev/null --max-time 1 "$URL"; }

open_window() {
    # Chromium en modo --app: ventana única sin pestañas. Firefox u
    # otros navegadores abren pestaña normal como plan B.
    local b
    for b in chromium chromium-browser google-chrome firefox; do
        if command -v "$b" >/dev/null 2>&1; then
            case "$b" in
                *chrom*)
                    # --password-store=basic: evita el diálogo "Choose
                    # password for new keyring" del llavero GNOME.
                    "$b" --app="$URL" --password-store=basic \
                        >/dev/null 2>&1 & ;;
                *)
                    "$b" "$URL" >/dev/null 2>&1 & ;;
            esac
            return 0
        fi
    done
}

# Ya hay servidor corriendo: solo (re)abre la ventana y sale.
if up; then
    open_window
    exit 0
fi

if [ ! -x "$FLET_BIN" ]; then
    echo "[dashboard] ERROR: no existe $FLET_BIN (revisa VENV)." >&2
    exit 1
fi

mkdir -p "$DASH_DIR/data" "$DASH_DIR/app/assets/exports"
cd "$DASH_DIR"

# BROWSER=true anula el auto-open de flet (usa webbrowser.open): la
# ventana la abrimos nosotros en modo app.
export BROWSER=true
"$FLET_BIN" run --web --port "$PORT" app/main.py \
    >> "$DASH_DIR/data/dashboard.log" 2>&1 &
FLET_PID=$!

# Espera a que el servidor responda antes de abrir la ventana.
for _ in $(seq 1 60); do
    up && break
    sleep 0.5
done
open_window

wait "$FLET_PID"
