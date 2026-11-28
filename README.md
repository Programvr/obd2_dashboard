# OBD2 Dashboard

App Python multiplataforma (PC + Android + Raspberry Pi) para visualizar
los datos que `captura_datos_mazda_bt50` guarda en el espejo local (JSONL):

- **Tiempo real**: tarjetas con el valor más reciente de cada PID.
- **Histórico**: gráfica de línea por PID con ventanas de 15min a 24h.

Construida con [Flet](https://flet.dev) (Flutter para Python).

## Setup

```powershell
cd C:\Repositorio_code\obd2_dashboard
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # edítalo: ruta al JSONL del capturador
```

## Ejecutar en PC

```powershell
flet run app/main.py
```

Abre una ventana de escritorio nativa.

## Botón "Iniciar captura" (solo Raspberry Pi)

La barra superior tiene un botón que lanza/detiene la captura del repo
`captura_datos_mazda_bt50` en la misma Pi, con selector **ELM327 real /
Emulador**. Internamente ejecuta `scripts/start_capture.sh`, que hace
la secuencia completa:

```bash
sdptool browse <MAC>          # detecta el canal RFCOMM del servicio
sudo hciconfig hci0 lm master
sudo rfcomm release all
sudo rfcomm bind 0 <MAC> <canal>
cd $CAPTURE_DIR && .venv/bin/python -m src.main
```

Configurable en `.env`: `CAPTURE_DIR`, `CAPTURE_VENV`, `OBD_ELM_MAC`,
`OBD_ELM_SERVICE`, `OBD_EMU_MAC`, `OBD_EMU_SERVICE`.

### Permisos: sudo sin password

El script usa `sudo -n` para `hciconfig`/`rfcomm` — si pidiera password
se quedaría bloqueado sin mostrar error. Crea la regla sudoers:

```bash
sudo visudo -f /etc/sudoers.d/obd2-capture
```

Contenido (ajusta el usuario si no es `mazda`):

```
mazda ALL=(ALL) NOPASSWD: /usr/bin/hciconfig, /usr/bin/rfcomm
```

La salida del capturador queda en `data/capture.log` (el icono de
refrescar junto al botón la muestra en pantalla).

### Botón "Limpiar datos"

Vacía `readings_local.jsonl` pidiendo confirmación. El capturador abre
el archivo en modo append en cada escritura, así que sigue guardando
sin problema después de limpiar. La vista Live también se resetea.

### Selector de PIDs (máx. 8)

El botón **PIDs** abre un diálogo con checkboxes para elegir qué PIDs
capturar. Por defecto vienen marcados los 8 de la simulación
(`accelerator_pos_d`, `coolant_temp`, `engine_load`,
`fuel_rail_pressure_direct`, `intake_pressure`, `intake_temp`, `maf`,
`rpm`).

Al aplicar, el dashboard escribe `data/pids_select.json` junto al
JSONL (en el repo del capturador). El capturador relee ese archivo en
cada ciclo, así que **el cambio se aplica en caliente sin reiniciar la
captura**: el ciclo siguiente ya consulta solo los PIDs elegidos, y la
vista Live muestra solo esas tarjetas.

## Ejecutar en Android (desarrollo, sin compilar)

1. Instala la app **Flet** desde Play Store en el teléfono.
2. En el PC, con el teléfono en la misma red Wi-Fi:

```powershell
flet run --android app/main.py
```

3. Escanea el QR que aparece con la app Flet del teléfono.

## Compilar APK (distribución)

Requiere Flutter SDK + Android SDK instalados:

```powershell
flet build apk
```

Genera el APK instalable en `build/apk/`.

## Notas

- La app lee **directo del espejo JSONL** que escribe el capturador:
  no necesita base de datos ni internet.
- Los documentos se guardan así: `{timestamp, readings: {rpm: 850},
  units: {...}, session_id, vehicle_id}` — la app solo los lee.
