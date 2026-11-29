#!/usr/bin/env bash
# Detiene TODO lo del proyecto OBD-II:
#   - servidor web del dashboard (flet run --web)
#   - script de captura (start_capture.sh) si sigue vivo
#   - proceso capturador (python -m src.main)
#   - bind RFCOMM (/dev/rfcomm0)
#
# Pensado para un acceso directo del escritorio: sin terminal, avisa
# por notificación si hay notify-send disponible.

# -9 inmediato: se pide paro instantáneo, sin esperar SIGTERM.
# app/main.py es el proceso hijo que realmente sirve el puerto —
# matar solo al supervisor "flet run" lo deja huérfano y vivo.
pkill -9 -f "app/main\.py" 2>/dev/null || true
pkill -9 -f "flet.*run" 2>/dev/null || true

# Captura: primero el script (por si está a medio SDP/bind), luego
# el proceso Python del servicio.
pkill -9 -f "start_capture\.sh" 2>/dev/null || true
pkill -9 -f "python.*-m src\.main" 2>/dev/null || true

# Navegador local del dashboard: flet abre la URL por argumento, así
# que el proceso del navegador lleva ":PUERTO" en su línea de comando.
PORT="${DASH_PORT:-8550}"
pkill -9 -f ":$PORT" 2>/dev/null || true

# Libera /dev/rfcomm0 (sudoers ya permite rfcomm sin clave).
sudo -n rfcomm release all 2>/dev/null || true

# Logs limpios para el próximo arranque: capture.log es el que muestra
# la pestaña Log del dashboard; dashboard.log crece sin límite y cada
# sesión nueva arranca vacía. ": >" trunca aunque algún proceso aún lo
# tenga abierto en modo append — sin corromper el escritor.
DASH_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
: > "$DASH_DIR/data/capture.log" 2>/dev/null || true
: > "$DASH_DIR/data/dashboard.log" 2>/dev/null || true

if command -v notify-send >/dev/null 2>&1; then
    notify-send "OBD2 Dashboard" "Dashboard and capture stopped." \
        2>/dev/null || true
fi
exit 0
