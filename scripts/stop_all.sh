#!/usr/bin/env bash
# Detiene TODO lo del proyecto OBD-II:
#   - servidor web del dashboard (flet run --web)
#   - script de captura (start_capture.sh) si sigue vivo
#   - proceso capturador (python -m src.main)
#   - bind RFCOMM (/dev/rfcomm0)
#
# Pensado para un acceso directo del escritorio: sin terminal, avisa
# por notificación si hay notify-send disponible.

# Dashboard web: el venv deja el proceso como "flet run --web ...".
pkill -f "flet run --web" 2>/dev/null || true

# Captura: primero el script (por si está a medio SDP/bind), luego
# el proceso Python del servicio.
pkill -f "start_capture.sh" 2>/dev/null || true
pkill -f "python.*-m src.main" 2>/dev/null || true

# Libera /dev/rfcomm0 (sudoers ya permite rfcomm sin clave).
sudo -n rfcomm release all 2>/dev/null || true

if command -v notify-send >/dev/null 2>&1; then
    notify-send "OBD2 Dashboard" "Dashboard y captura detenidos." \
        2>/dev/null || true
fi
exit 0
