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

if command -v notify-send >/dev/null 2>&1; then
    notify-send "OBD2 Dashboard" "Dashboard and capture stopped." \
        2>/dev/null || true
fi
exit 0
