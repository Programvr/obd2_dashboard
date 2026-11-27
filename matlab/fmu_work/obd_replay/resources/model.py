"""Reproductor de lecturas OBD-II (UniFMU, FMI 2.0 Co-Simulation).

El tiempo del FMU = segundos desde el inicio del log. Las salidas son
un Real por PID; los huecos de captura se rellenan con hold del ultimo
valor. Las variables se exponen como atributos cuyo nombre coincide
con el ScalarVariable del modelDescription.xml (el backend de unifmu
mapea valueReference -> nombre de atributo).
"""

import bisect
import csv
import pickle
from datetime import datetime
from pathlib import Path

from fmi2 import Fmi2FMU, Fmi2Status


class Model(Fmi2FMU):
    def __init__(self, reference_to_attr=None) -> None:
        super().__init__(reference_to_attr)
        self._load_csv(Path(__file__).resolve().parent / "obd.csv")
        self._idx = 0
        self._update_outputs()

    # --------------------------------------------------------------
    # Datos
    # --------------------------------------------------------------
    def _load_csv(self, path: Path):
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        if len(rows) < 2:
            raise RuntimeError("obd.csv necesita al menos 2 lecturas")
        self._cols = [c for c in rows[0] if c != "timestamp"]
        t0 = self._ts(rows[0]["timestamp"])
        self._t = [self._ts(r["timestamp"]) - t0 for r in rows]
        self._data = {}
        for c in self._cols:
            vals, last = [], 0.0
            for r in rows:
                raw = (r.get(c) or "").strip()
                if raw:
                    last = float(raw)        # hold del ultimo valor
                vals.append(last)
            self._data[c] = vals

    @staticmethod
    def _ts(s: str) -> float:
        return datetime.fromisoformat(s).timestamp()

    def _update_outputs(self):
        for c in self._cols:
            setattr(self, c, self._data[c][self._idx])

    # --------------------------------------------------------------
    # FMI
    # --------------------------------------------------------------
    def do_step(self, current_time, step_size, no_step_prior):
        t = current_time + step_size
        i = bisect.bisect_right(self._t, t) - 1
        self._idx = max(0, min(i, len(self._t) - 1))
        self._update_outputs()
        return Fmi2Status.ok

    def serialize(self):
        return Fmi2Status.ok, pickle.dumps(self._idx)

    def deserialize(self, state):
        self._idx = pickle.loads(state)
        self._update_outputs()
        return Fmi2Status.ok


