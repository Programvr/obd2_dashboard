"""
FMU (FMI 2.0, Co-Simulation) que reproduce las lecturas OBD del CSV.

Build (requiere: pip install pythonfmu + compilador C — MSVC Build Tools):
    1. Copia el CSV exportado como  obd.csv  junto a este archivo.
    2. pythonfmu build -f obd_fmu_python.py obd.csv
       -> genera  OBDReplay.fmu
    3. En Simulink: bloque "FMU" (User-Defined Functions) -> apuntar al .fmu
       (la maquina que lo ejecute necesita Python + pythonfmu instalados).

El tiempo del FMU = segundos desde el inicio del log. Salidas = un Real
por PID numerico, con hold del ultimo valor en los huecos.
"""

import bisect
import csv
from pathlib import Path

from pythonfmu import Fmi2Slave, Fmi2Causality, Real


class OBDReplay(Fmi2Slave):
    """Reproduce el log OBD como senales de salida."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # El CSV viaja dentro del FMU en resources/
        res = Path(getattr(self, "resources", Path(".")))
        self._load(res / "obd.csv")
        for key in self._cols:
            setattr(self, key, 0.0)
            self.register_variable(
                Real(key, causality=Fmi2Causality.output))

    # --------------------------------------------------------------
    def _load(self, path: Path):
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        if len(rows) < 2:
            raise ValueError("obd.csv tiene menos de 2 lecturas")
        self._cols = [c for c in rows[0] if c != "timestamp"]

        t0 = self._parse_ts(rows[0]["timestamp"])
        self._t = [self._parse_ts(r["timestamp"]) - t0 for r in rows]
        self._data = {}
        for c in self._cols:
            vals, last = [], 0.0
            for r in rows:
                raw = (r.get(c) or "").strip()
                if raw:
                    last = float(raw)          # hold del ultimo valor
                vals.append(last)
            self._data[c] = vals

    @staticmethod
    def _parse_ts(s: str) -> float:
        from datetime import datetime
        return datetime.fromisoformat(s).timestamp()

    # --------------------------------------------------------------
    def do_step(self, current_time: float, step_size: float) -> bool:
        t = current_time + step_size
        i = bisect.bisect_right(self._t, t) - 1
        i = max(0, min(i, len(self._t) - 1))
        for c in self._cols:
            setattr(self, c, self._data[c][i])
        return True
