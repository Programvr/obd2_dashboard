r"""Construye OBDReplay.fmu (FMI 2.0 Co-Simulation, backend UniFMU+Python).

Uso:
    python build_fmu.py [ruta\al\csv]
    # sin argumento: toma el CSV mas reciente de ..\\exports\\

Que hace:
    1. Copia el CSV a fmu_work/obd_replay/resources/obd.csv
    2. Genera modelDescription.xml (una salida Real por columna del CSV)
    3. Fija launch.toml: backend zmq + python absoluto de este venv
       (asi Simulink encuentra el backend aunque el venv no este en PATH)
    4. Empaqueta el directorio como OBDReplay.fmu

La maquina que EJECUTE el FMU necesita este mismo Python con pyzmq
(pip install pyzmq). No requiere compilador.
"""

import csv
import shutil
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FMU_DIR = HERE / "fmu_work" / "obd_replay"
RES = FMU_DIR / "resources"
OUT_FMU = HERE / "OBDReplay.fmu"


def pick_csv() -> Path:
    if len(sys.argv) > 1:
        p = Path(sys.argv[1])
        if p.is_file():
            return p
        sys.exit(f"CSV no encontrado: {p}")
    cand = sorted((HERE.parent / "exports").glob("obd_*.csv"),
                  key=lambda p: p.stat().st_mtime)
    if not cand:
        sys.exit("No hay CSV en obd2_dashboard\\exports\\ — "
                 "usa el boton de descarga del dashboard primero.")
    return cand[-1]


def columns_of(csv_path: Path) -> list[str]:
    with open(csv_path, newline="", encoding="utf-8") as fh:
        cols = next(csv.reader(fh))
    return [c for c in cols if c and c != "timestamp"]


def write_model_description(cols: list[str]) -> None:
    vars_xml, outs_xml = [], []
    for i, name in enumerate(cols):
        vars_xml.append(
            f'    <ScalarVariable name="{name}" valueReference="{i}" '
            'variability="continuous" causality="output" '
            'initial="calculated">\n'
            '      <Real />\n'
            '    </ScalarVariable>\n')
        outs_xml.append(
            f'      <Unknown index="{i + 1}" dependencies="" />\n')
    xml = (
        '<?xml version=\'1.0\' encoding=\'utf-8\'?>\n'
        '<fmiModelDescription fmiVersion="2.0" modelName="OBDReplay" '
        f'guid="{uuid.uuid4()}" author="obd2_dashboard" '
        f'generationDateAndTime="'
        f'{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}" '
        'variableNamingConvention="flat" generationTool="unifmu">\n'
        '  <CoSimulation modelIdentifier="unifmu" '
        'needsExecutionTool="true" '
        'canNotUseMemoryManagementFunctions="false" '
        'canHandleVariableCommunicationStepSize="true" />\n'
        '  <ModelVariables>\n' + "".join(vars_xml) +
        '  </ModelVariables>\n'
        '  <ModelStructure>\n'
        '    <Outputs>\n' + "".join(outs_xml) +
        '    </Outputs>\n'
        '    <InitialUnknowns>\n' + "".join(outs_xml) +
        '    </InitialUnknowns>\n'
        '  </ModelStructure>\n'
        '</fmiModelDescription>\n')
    (FMU_DIR / "modelDescription.xml").write_text(xml, encoding="utf-8")


def write_launch_toml() -> None:
    py = Path(sys.executable).as_posix()
    (RES / "launch.toml").write_text(
        'backend = "zmq"\n\n'
        '[grpc]\n'
        'linux = ["python3", "backend_grpc.py"]\n'
        'macos = ["python3", "backend_grpc.py"]\n'
        'windows = ["python", "backend_grpc.py"]\n\n'
        '[zmq]\n'
        'linux = ["python3", "backend_schemaless_rpc.py"]\n'
        'macos = ["python3", "backend_schemaless_rpc.py"]\n'
        'serialization_format = "Pickle"\n'
        f'windows = ["{py}", "backend_schemaless_rpc.py"]\n',
        encoding="utf-8")


def pack_fmu() -> None:
    with zipfile.ZipFile(OUT_FMU, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(FMU_DIR.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(FMU_DIR).as_posix())


def main() -> None:
    csv_src = pick_csv()
    cols = columns_of(csv_src)
    if not cols:
        sys.exit("El CSV no tiene columnas de PIDs.")
    shutil.copy(csv_src, RES / "obd.csv")
    write_model_description(cols)
    write_launch_toml()
    pack_fmu()
    print(f"OK: {OUT_FMU}")
    print(f"CSV: {csv_src.name} | salidas: {', '.join(cols)}")


if __name__ == "__main__":
    main()
