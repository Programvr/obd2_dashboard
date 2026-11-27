# OBD2 Dashboard

App Python multiplataforma (PC + Android) para visualizar los datos que
`captura_datos_obd2` guarda en MongoDB Atlas:

- **Tiempo real**: tarjetas con el valor más reciente de cada PID.
- **Histórico**: gráfica de línea por PID con ventanas de 15min a 24h.

Construida con [Flet](https://flet.dev) (Flutter para Python).

## Setup

```powershell
cd C:\Repositorio_code\obd2_dashboard
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # edítalo: mismo MONGO_URI que el de captura
```

## Ejecutar en PC

```powershell
flet run app/main.py
```

Abre una ventana de escritorio nativa.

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

- La app lee **directo de MongoDB Atlas** (pymongo): el teléfono necesita
  internet y la IP whitelist de Atlas debe permitirla (0.0.0.0/0 si es móvil).
- Los documentos se guardan así: `{timestamp, readings: {rpm: 850},
  units: {...}, session_id, vehicle_id}` — la app solo los lee.
