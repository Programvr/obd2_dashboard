"""
OBD-II PID metadata: display name, short unit and (min/max) range
used to draw each PID as a gauge on the live view.
"""

# key: {"en": name, "unit": short unit, "min": min, "max": max}
# "max": None  →  no gauge ring (value only)
PID_META: dict[str, dict] = {
    "rpm":                   {"en": "Engine RPM",
                            "unit": "rpm",   "min": 0,    "max": 7000},
    "speed":                 {"en": "Speed",
                            "unit": "km/h",  "min": 0,    "max": 220},
    "engine_load":           {"en": "Engine load",
                            "unit": "%",     "min": 0,    "max": 100},
    "absolute_load":         {"en": "Absolute load",
                            "unit": "%",     "min": 0,    "max": 100},
    "coolant_temp":          {"en": "Coolant temp",
                            "unit": "°C",    "min": 0,    "max": 130},
    "engine_oil_temp":       {"en": "Oil temp",
                            "unit": "°C",    "min": 0,    "max": 150},
    "intake_temp":           {"en": "Intake air temp",
                            "unit": "°C",    "min": 0,    "max": 80},
    "ambient_air_temp":      {"en": "Ambient temp",
                            "unit": "°C",    "min": -10,  "max": 60},
    # python-OBD misspells the command name ("ambiant")
    "ambiant_air_temp":      {"en": "Ambient temp",
                            "unit": "°C",    "min": -10,  "max": 60},
    "intake_pressure":       {"en": "Intake MAP",
                            "unit": "kPa",   "min": 0,    "max": 105},
    "barometric_pressure":   {"en": "Barometric press.",
                            "unit": "kPa",   "min": 60,   "max": 110},
    "fuel_pressure":         {"en": "Fuel pressure",
                            "unit": "kPa",   "min": 0,    "max": 800},
    "short_fuel_trim_1":     {"en": "Short trim B1",
                            "unit": "%",     "min": -25,  "max": 25},
    "long_fuel_trim_1":      {"en": "Long trim B1",
                            "unit": "%",     "min": -25,  "max": 25},
    "short_fuel_trim_2":     {"en": "Short trim B2",
                            "unit": "%",     "min": -25,  "max": 25},
    "long_fuel_trim_2":      {"en": "Long trim B2",
                            "unit": "%",     "min": -25,  "max": 25},
    "maf":                   {"en": "Air flow MAF",
                            "unit": "g/s",   "min": 0,    "max": 200},
    "throttle_pos":          {"en": "Throttle pos.",
                            "unit": "%",     "min": 0,    "max": 100},
    "relative_throttle_pos": {"en": "Rel. throttle",
                            "unit": "%",     "min": 0,    "max": 100},
    "timing_advance":        {"en": "Timing advance",
                            "unit": "°",     "min": -15,  "max": 60},
    "fuel_level":            {"en": "Fuel level",
                            "unit": "%",     "min": 0,    "max": 100},
    "elm_voltage":           {"en": "Adapter voltage",
                            "unit": "V",     "min": 10,   "max": 18},
    "control_module_voltage": {"en": "ECU voltage",
                               "unit": "V",  "min": 10,   "max": 18},
    "commanded_equiv_ratio": {"en": "Lambda ratio",
                            "unit": "λ",     "min": 0.5,  "max": 1.5},
    "o2_b1s1":               {"en": "O2 sensor B1 up",
                            "unit": "V",     "min": 0,    "max": 1},
    "o2_b1s2":               {"en": "O2 sensor B1 down",
                            "unit": "V",     "min": 0,    "max": 1},
    "fuel_rate":             {"en": "Fuel rate",
                            "unit": "L/h",   "min": 0,    "max": 30},
    "run_time":              {"en": "Engine run time",
                            "unit": "s",     "min": 0,    "max": None},
}

# Representative icon per variable type (ft.Icons names).
PID_ICONS: dict[str, str] = {
    "rpm": "AUTORENEW",
    "speed": "DIRECTIONS_CAR",
    "engine_load": "SHOW_CHART",
    "absolute_load": "SHOW_CHART",
    "coolant_temp": "THERMOSTAT",
    "engine_oil_temp": "THERMOSTAT",
    "intake_temp": "THERMOSTAT",
    "ambient_air_temp": "WB_SUNNY",
    "ambiant_air_temp": "WB_SUNNY",
    "intake_pressure": "COMPRESS",
    "barometric_pressure": "COMPRESS",
    "fuel_pressure": "COMPRESS",
    "short_fuel_trim_1": "TUNE",
    "long_fuel_trim_1": "TUNE",
    "short_fuel_trim_2": "TUNE",
    "long_fuel_trim_2": "TUNE",
    "maf": "AIR",
    "throttle_pos": "SHOW_CHART",
    "relative_throttle_pos": "SHOW_CHART",
    "timing_advance": "SCHEDULE",
    "fuel_level": "LOCAL_GAS_STATION",
    "elm_voltage": "BOLT",
    "control_module_voltage": "BOLT",
    "commanded_equiv_ratio": "BALANCE",
    "o2_b1s1": "BALANCE",
    "o2_b1s2": "BALANCE",
    "fuel_rate": "WATER_DROP",
    "run_time": "TIMER",
}

_FALLBACK = {"en": None, "unit": "", "min": 0, "max": None,
             "icon": "SHOW_CHART"}


def meta_for(key: str) -> dict:
    """PID metadata; fallback: name derived from the key itself."""
    meta = PID_META.get(key, _FALLBACK)
    return {**meta,
            "en": meta["en"] or key.replace("_", " ").title(),
            "icon": PID_ICONS.get(key, "SHOW_CHART")}


def display_name(key: str) -> str:
    """Just the display name."""
    return meta_for(key)["en"]
