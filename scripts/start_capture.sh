#!/usr/bin/env bash
# ============================================================================
# Inicia la captura OBD-II de captura_datos_mazda_bt50 en la Raspberry Pi.
#
#   start_capture.sh [elm|emulator]
#
#     elm       ELM327 real (MAC OBD_ELM_MAC, servicio "OBDII")
#     emulator  emulador ESP32/ESP (MAC OBD_EMU_MAC, servicio "OBDII Emulator")
#
# Secuencia:
#   1. sdptool browse <MAC>  -> detecta el canal RFCOMM del servicio OBD
#   2. hciconfig hci0 lm master + rfcomm release all
#   3. rfcomm bind 0 <MAC> <canal>   -> crea /dev/rfcomm0
#   4. cd $CAPTURE_DIR && .venv/bin/python -m src.main
#
# Configurable por variables de entorno (ver .env.example del dashboard):
#   CAPTURE_DIR      ruta del repo capturador (default ~/mazdabt50/captura_datos_mazda_bt50)
#   CAPTURE_VENV     venv del capturador    (autodetectado: $CAPTURE_DIR/.venv,
#                     ../.venv, ~/mazdabt50/.venv, ~/.venv; esta var lo fija)
#   OBD_ELM_MAC      MAC del ELM327 real    (default 01:23:45:67:89:BA)
#   OBD_ELM_SERVICE  nombre SDP del servicio(default OBDII)
#   OBD_EMU_MAC      MAC del emulador       (default 84:9E:56:09:99:60)
#   OBD_EMU_SERVICE  servicio del emulador  (default OBDII Emulator)
#
# Requiere sudo sin password para hciconfig y rfcomm (ver README, sección
# "Botón de captura"). Los comandos usan `sudo -n`: si falta el permiso,
# el script falla inmediatamente en vez de quedarse pidiendo password.
# ============================================================================

set -u

DEVICE="${1:-elm}"

CAPTURE_DIR="${CAPTURE_DIR:-$HOME/mazdabt50/captura_datos_mazda_bt50}"

# Venv del capturador: se prueba CAPTURE_VENV y después ubicaciones
# habituales (dentro del repo, un nivel arriba, home).
if [ -n "${CAPTURE_VENV:-}" ]; then
    VENV_CANDIDATES="$CAPTURE_VENV"
else
    VENV_CANDIDATES="$CAPTURE_DIR/.venv $CAPTURE_DIR/../.venv $HOME/mazdabt50/.venv $HOME/.venv"
fi
CAPTURE_VENV=""
for c in $VENV_CANDIDATES; do
    if [ -x "$c/bin/python" ]; then
        CAPTURE_VENV="$c"
        break
    fi
done

case "$DEVICE" in
  elm)
    MAC="${OBD_ELM_MAC:-01:23:45:67:89:BA}"
    SERVICE="${OBD_ELM_SERVICE:-OBDII}"
    ;;
  emulator|emu)
    MAC="${OBD_EMU_MAC:-84:9E:56:09:99:60}"
    SERVICE="${OBD_EMU_SERVICE:-OBDII Emulator}"
    ;;
  *)
    echo "Uso: $0 [elm|emulator]" >&2
    exit 2
    ;;
esac

echo "[capture] Dispositivo: $DEVICE ($MAC, servicio '$SERVICE')"

# --- 1) Detectar canal RFCOMM con sdptool ----------------------------------
echo "[capture] Consultando servicios SDP en $MAC ..."
BROWSE_OUT="$(sdptool browse "$MAC" 2>&1)" || {
    echo "[capture] ERROR: sdptool browse falló:" >&2
    echo "$BROWSE_OUT" >&2
    exit 1
}

# El bloque del servicio contiene "Service Name: <SERVICE>" y, unas líneas
# más abajo, "Channel: N". Se toma el primer Channel después del nombre.
CHANNEL="$(echo "$BROWSE_OUT" | grep -A8 "Service Name: $SERVICE" \
           | grep -m1 -oP 'Channel: \K[0-9]+' || true)"

if [ -z "$CHANNEL" ]; then
    echo "[capture] ERROR: no se encontró el servicio '$SERVICE' en $MAC." >&2
    echo "$BROWSE_OUT" | grep -E "Service Name|Channel" >&2 || true
    exit 1
fi
echo "[capture] Canal RFCOMM detectado: $CHANNEL"

# --- 2) Preparar Bluetooth ---------------------------------------------------
# Si quedó un capturador huérfano de una corrida anterior (dashboard
# reiniciado, Ctrl+C forzado, etc.) seguiría peleando /dev/rfcomm0:
# dos procesos abren/cierran la sesión RFCOMM alternadamente.
pkill -f "python.*-m src.main" 2>/dev/null || true
sudo -n hciconfig hci0 lm master || {
    echo "[capture] ERROR: hciconfig requiere sudo (configura sudoers)." >&2
    exit 1
}
sudo -n rfcomm release all 2>/dev/null || true
sudo -n rfcomm bind 0 "$MAC" "$CHANNEL" || {
    echo "[capture] ERROR: rfcomm bind falló (adaptador apagado o fuera de rango)." >&2
    exit 1
}
echo "[capture] /dev/rfcomm0 enlazado a $MAC canal $CHANNEL"

# --- 3) Lanzar el capturador --------------------------------------------------
if [ -z "$CAPTURE_VENV" ]; then
    echo "[capture] ERROR: no existe venv en: $VENV_CANDIDATES" >&2
    exit 1
fi

echo "[capture] Iniciando captura en $CAPTURE_DIR ..."
cd "$CAPTURE_DIR"
exec "$CAPTURE_VENV/bin/python" -m src.main
