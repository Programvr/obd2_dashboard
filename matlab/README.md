# OBD → FMU (para MATLAB/Simulink)

Convierte las lecturas OBD-II exportadas del dashboard en un **FMU**
(Functional Mock-up Unit, FMI 2.0) que reproduce las señales
(rpm, velocidad, MAP, temperaturas…) como salidas en el tiempo.

## Qué MATLAB necesitas

- **Versión**: la más reciente que tu licencia permita — **R2024b o
  superior recomendado**. Mínimo absoluto para *importar* FMUs:
  R2017b. Para FMI 3.0: R2023a+ (nuestro FMU es 2.0, no hace falta).
- **Toolboxes para IMPORTAR** el .fmu (ruta B, solo correr la
  simulación): solo **Simulink** — nada más.
- **Toolboxes para EXPORTAR** el .fmu (ruta A): Simulink +
  **FMU Builder** (add-on gratis en Add-On Explorer; pide MATLAB Coder
  y Simulink Coder) o **Simulink Compiler**. Las licencias
  universitarias suelen traerlos todos.
- **Alternativa sin descarga**: **MATLAB Online** (matlab.mathworks.com)
  — corre Simulink en el navegador y también importa/exporta FMUs.
- Descarga: mathworks.com > Downloads > inicia sesión con tu
  cuenta/licencia (estudiantil o institucional).

## Paso a paso completo

1. **Captura**: corre `python -m src.main` en captura_datos_obd2.
2. **Exporta**: botón ⬇ del dashboard → `exports/obd_*.csv`.
3. **Elige ruta**:
   - Ruta A (tienes Simulink + Coder/Compiler): `build_obd_model` →
     `export_obd_fmu` → `obd_replay.fmu`.
   - Ruta B (solo Python, sin toolboxes de codegen):
     `pip install pythonfmu` + CMake + MSVC Build Tools →
     `pythonfmu build -f obd_fmu_python.py obd.csv` → `OBDReplay.fmu`.
4. **Importa en Simulink**: bloque *User-Defined Functions > FMU* →
   selecciona el `.fmu` → conecta scopes → Run.

## Flujo general

```text
Dashboard (botón ⬇) → exports/obd_*.csv → [ruta A | ruta B] → .fmu
                                                                  ↓
                                          Simulink: bloque "FMU" lo
                                          importa y reproduce datos
```

## Ruta A — Simulink (recomendada si tienes Simulink)

Requiere: MATLAB + Simulink + uno de:
- **FMU Builder** (add-on gratis: Home > Add-Ons > Get Add-Ons > "FMU Builder"), o
- **Simulink Compiler** / Simulink Coder.

```matlab
% 1. Exporta el CSV desde el dashboard (botón ⬇) → obd2_dashboard\exports\
% 2. En MATLAB:
cd('C:\Repositorio_code\obd2_dashboard\matlab')
build_obd_model          % crea obd_replay.slx (reloj + 1 LUT por PID)
open_system('obd_replay')% revisa el modelo
sim('obd_replay')        % prueba la reproducción

% 3. Exportar el FMU:
export_obd_fmu           % si tienes FMU Builder (usa exportToFMU)
%   o manual: Simulation > Save As > Export Model To > Standalone FMU
```

Resultado: `obd_replay.fmu` — FMI 2.0 Co-Simulation, un output por PID.
El FMU **embebe los datos compilados** — no necesita el CSV en la máquina
destino.

## Ruta B — pythonfmu (sin licencias extra, solo Python + compilador C)

Requiere: `pip install pythonfmu` y un compilador C
(Visual Studio Build Tools, gratis).

```powershell
# 1. Copia el CSV exportado como obd.csv en esta carpeta
copy ..\exports\obd_YYYYMMDD_HHMMSS.csv .\obd.csv

# 2. Construir el FMU (empaqueta el CSV como recurso)
pythonfmu build -f obd_fmu_python.py obd.csv
# -> OBDReplay.fmu

# 3. Probarlo sin MATLAB (opcional):
pip install fmpy
python -m fmpy.gui OBDReplay.fmu   # o: python -c "import fmpy; fmpy.dump('OBDReplay.fmu')"
```

> En la máquina que **ejecuta** este FMU hace falta Python + pythonfmu
> (el FMU embebe el intérprete Python). La ruta A produce un FMU
> autocontenido — preferible para distribuir.

## Importar el FMU en Simulink

1. Modelo nuevo → Library Browser → **Simulink > User-Defined Functions > FMU**.
2. Doble clic al bloque → "FMU name" → selecciona el `.fmu`.
3. Las salidas del bloque son los PIDs (rpm, coolant_temp, etc.).
   Conecta scopes o tu lógica de simulación.

## Notas

- El tiempo del FMU son segundos desde el inicio del log (UTC naive).
- Los huecos de captura (PID que no respondió) se rellenan con *hold*
  del último valor — la señal nunca cae a cero falsamente.
- Para regenerar el FMU con datos nuevos: exporta CSV otra vez y repite
  el paso de construcción.
