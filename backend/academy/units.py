"""Universal SI unit conversion, dimensional registry, and CODATA physical constants."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from backend.services.openrouter import InterpretationError


@dataclass(frozen=True)
class UnitSpec:
    dimension: str
    si_unit: str
    scale: float
    offset: float = 0.0  # si = (value + offset) * scale  (or value * scale + offset when scale == 1)


@dataclass(frozen=True)
class ConstantSpec:
    symbol: str
    label: str
    value: float
    unit: str


# Standard CODATA SI physical constants. School gravity uses 9.8 m/s² for consistency with existing solvers.
CONSTANTS: dict[str, ConstantSpec] = {
    "g": ConstantSpec("g", "Gravedad terrestre estándar", 9.8, "m/s²"),
    "g_std": ConstantSpec("g_std", "Gravedad estándar", 9.80665, "m/s²"),
    "G": ConstantSpec("G", "Constante de gravitación universal", 6.67430e-11, "m³/(kg·s²)"),
    "c": ConstantSpec("c", "Velocidad de la luz en el vacío", 2.99792458e8, "m/s"),
    "h_planck": ConstantSpec("h_planck", "Constante de Planck", 6.62607015e-34, "J·s"),
    "hbar": ConstantSpec("hbar", "Constante de Planck reducida", 1.054571817e-34, "J·s"),
    "k_B": ConstantSpec("k_B", "Constante de Boltzmann", 1.380649e-23, "J/K"),
    "R_gas": ConstantSpec("R_gas", "Constante universal de los gases", 8.314462618, "J/(mol·K)"),
    "N_A": ConstantSpec("N_A", "Número de Avogadro", 6.02214076e23, "1/mol"),
    "e_charge": ConstantSpec("e_charge", "Carga elemental", 1.602176634e-19, "C"),
    "k_e": ConstantSpec("k_e", "Constante de Coulomb", 8.9875517923e9, "N·m²/C²"),
    "eps_0": ConstantSpec("eps_0", "Permitividad del vacío", 8.8541878128e-12, "F/m"),
    "mu_0": ConstantSpec("mu_0", "Permeabilidad magnética del vacío", 1.25663706212e-6, "N/A²"),
    "m_e": ConstantSpec("m_e", "Masa del electrón", 9.1093837015e-31, "kg"),
    "m_p": ConstantSpec("m_p", "Masa del protón", 1.67262192369e-27, "kg"),
    "sigma_sb": ConstantSpec("sigma_sb", "Constante de Stefan-Boltzmann", 5.670374419e-8, "W/(m²·K⁴)"),
}


# Canonical alias table (case-sensitive keys checked first, then lower-case fallback).
_EXACT_UNITS: dict[str, UnitSpec] = {
    # Length -> m
    "m": UnitSpec("length", "m", 1.0),
    "km": UnitSpec("length", "m", 1e3),
    "cm": UnitSpec("length", "m", 1e-2),
    "mm": UnitSpec("length", "m", 1e-3),
    "μm": UnitSpec("length", "m", 1e-6),
    "um": UnitSpec("length", "m", 1e-6),
    "nm": UnitSpec("length", "m", 1e-9),
    "pm": UnitSpec("length", "m", 1e-12),
    "Å": UnitSpec("length", "m", 1e-10),
    "ft": UnitSpec("length", "m", 0.3048),
    "in": UnitSpec("length", "m", 0.0254),
    "mi": UnitSpec("length", "m", 1609.344),
    # Area -> m²
    "m²": UnitSpec("area", "m²", 1.0),
    "m^2": UnitSpec("area", "m²", 1.0),
    "cm²": UnitSpec("area", "m²", 1e-4),
    "cm^2": UnitSpec("area", "m²", 1e-4),
    "mm²": UnitSpec("area", "m²", 1e-6),
    "km²": UnitSpec("area", "m²", 1e6),
    # Volume -> m³
    "m³": UnitSpec("volume", "m³", 1.0),
    "m^3": UnitSpec("volume", "m³", 1.0),
    "L": UnitSpec("volume", "m³", 1e-3),
    "l": UnitSpec("volume", "m³", 1e-3),
    "mL": UnitSpec("volume", "m³", 1e-6),
    "ml": UnitSpec("volume", "m³", 1e-6),
    "cm³": UnitSpec("volume", "m³", 1e-6),
    "cm^3": UnitSpec("volume", "m³", 1e-6),
    "dm³": UnitSpec("volume", "m³", 1e-3),
    # Mass -> kg
    "kg": UnitSpec("mass", "kg", 1.0),
    "g": UnitSpec("mass", "kg", 1e-3),
    "mg": UnitSpec("mass", "kg", 1e-6),
    "t": UnitSpec("mass", "kg", 1e3),
    "ton": UnitSpec("mass", "kg", 1e3),
    "lb": UnitSpec("mass", "kg", 0.45359237),
    # Time -> s
    "s": UnitSpec("time", "s", 1.0),
    "seg": UnitSpec("time", "s", 1.0),
    "ms": UnitSpec("time", "s", 1e-3),
    "μs": UnitSpec("time", "s", 1e-6),
    "us": UnitSpec("time", "s", 1e-6),
    "ns": UnitSpec("time", "s", 1e-9),
    "min": UnitSpec("time", "s", 60.0),
    "h": UnitSpec("time", "s", 3600.0),
    "hr": UnitSpec("time", "s", 3600.0),
    "d": UnitSpec("time", "s", 86400.0),
    # Angle -> rad (note: keep deg explicit when needed via angle_deg)
    "rad": UnitSpec("angle", "rad", 1.0),
    "°": UnitSpec("angle", "rad", math.pi / 180.0),
    "º": UnitSpec("angle", "rad", math.pi / 180.0),
    "deg": UnitSpec("angle", "rad", math.pi / 180.0),
    # Speed -> m/s
    "m/s": UnitSpec("speed", "m/s", 1.0),
    "km/h": UnitSpec("speed", "m/s", 1.0 / 3.6),
    "cm/s": UnitSpec("speed", "m/s", 1e-2),
    # Acceleration -> m/s²
    "m/s²": UnitSpec("acceleration", "m/s²", 1.0),
    "m/s^2": UnitSpec("acceleration", "m/s²", 1.0),
    "m/s2": UnitSpec("acceleration", "m/s²", 1.0),
    "cm/s²": UnitSpec("acceleration", "m/s²", 1e-2),
    # Force -> N
    "N": UnitSpec("force", "N", 1.0),
    "kN": UnitSpec("force", "N", 1e3),
    "mN": UnitSpec("force", "N", 1e-3),
    "dyn": UnitSpec("force", "N", 1e-5),
    # Spring constant -> N/m
    "N/m": UnitSpec("spring_k", "N/m", 1.0),
    "N/cm": UnitSpec("spring_k", "N/m", 1e2),
    "kN/m": UnitSpec("spring_k", "N/m", 1e3),
    # Energy -> J
    "J": UnitSpec("energy", "J", 1.0),
    "kJ": UnitSpec("energy", "J", 1e3),
    "MJ": UnitSpec("energy", "J", 1e6),
    "mJ": UnitSpec("energy", "J", 1e-3),
    "eV": UnitSpec("energy", "J", 1.602176634e-19),
    "keV": UnitSpec("energy", "J", 1.602176634e-16),
    "MeV": UnitSpec("energy", "J", 1.602176634e-13),
    "cal": UnitSpec("energy", "J", 4.184),
    "kcal": UnitSpec("energy", "J", 4184.0),
    "Wh": UnitSpec("energy", "J", 3600.0),
    "kWh": UnitSpec("energy", "J", 3.6e6),
    # Power -> W
    "W": UnitSpec("power", "W", 1.0),
    "kW": UnitSpec("power", "W", 1e3),
    "MW": UnitSpec("power", "W", 1e6),
    "mW": UnitSpec("power", "W", 1e-3),
    "hp": UnitSpec("power", "W", 745.699872),
    # Pressure -> Pa
    "Pa": UnitSpec("pressure", "Pa", 1.0),
    "kPa": UnitSpec("pressure", "Pa", 1e3),
    "MPa": UnitSpec("pressure", "Pa", 1e6),
    "atm": UnitSpec("pressure", "Pa", 101325.0),
    "bar": UnitSpec("pressure", "Pa", 1e5),
    "mmHg": UnitSpec("pressure", "Pa", 133.322368),
    # Temperature -> K
    "K": UnitSpec("temperature", "K", 1.0, 0.0),
    "°C": UnitSpec("temperature", "K", 1.0, 273.15),
    "ºC": UnitSpec("temperature", "K", 1.0, 273.15),
    "°F": UnitSpec("temperature", "K", 5.0 / 9.0, 459.67),
    # Specific heat -> J/(kg·K)
    "J/(kg·K)": UnitSpec("specific_heat", "J/(kg·K)", 1.0),
    "J/(kg*K)": UnitSpec("specific_heat", "J/(kg·K)", 1.0),
    "J/(kg·°C)": UnitSpec("specific_heat", "J/(kg·K)", 1.0),
    "J/(kg*°C)": UnitSpec("specific_heat", "J/(kg·K)", 1.0),
    "J/(g·K)": UnitSpec("specific_heat", "J/(kg·K)", 1e3),
    "J/(g·°C)": UnitSpec("specific_heat", "J/(kg·K)", 1e3),
    "kJ/(kg·K)": UnitSpec("specific_heat", "J/(kg·K)", 1e3),
    # Electricity & Magnetism
    "V": UnitSpec("voltage", "V", 1.0),
    "mV": UnitSpec("voltage", "V", 1e-3),
    "kV": UnitSpec("voltage", "V", 1e3),
    "A": UnitSpec("current", "A", 1.0),
    "mA": UnitSpec("current", "A", 1e-3),
    "μA": UnitSpec("current", "A", 1e-6),
    "uA": UnitSpec("current", "A", 1e-6),
    "Ω": UnitSpec("resistance", "Ω", 1.0),
    "ohm": UnitSpec("resistance", "Ω", 1.0),
    "ohms": UnitSpec("resistance", "Ω", 1.0),
    "kΩ": UnitSpec("resistance", "Ω", 1e3),
    "MΩ": UnitSpec("resistance", "Ω", 1e6),
    "C": UnitSpec("charge", "C", 1.0),
    "mC": UnitSpec("charge", "C", 1e-3),
    "μC": UnitSpec("charge", "C", 1e-6),
    "uC": UnitSpec("charge", "C", 1e-6),
    "nC": UnitSpec("charge", "C", 1e-9),
    "pC": UnitSpec("charge", "C", 1e-12),
    "F": UnitSpec("capacitance", "F", 1.0),
    "mF": UnitSpec("capacitance", "F", 1e-3),
    "μF": UnitSpec("capacitance", "F", 1e-6),
    "uF": UnitSpec("capacitance", "F", 1e-6),
    "nF": UnitSpec("capacitance", "F", 1e-9),
    "pF": UnitSpec("capacitance", "F", 1e-12),
    "T": UnitSpec("magnetic_field", "T", 1.0),
    "mT": UnitSpec("magnetic_field", "T", 1e-3),
    "G_mag": UnitSpec("magnetic_field", "T", 1e-4),
    "H": UnitSpec("inductance", "H", 1.0),
    "mH": UnitSpec("inductance", "H", 1e-3),
    "μH": UnitSpec("inductance", "H", 1e-6),
    "Wb": UnitSpec("magnetic_flux", "Wb", 1.0),
    # Frequency & Waves
    "Hz": UnitSpec("frequency", "Hz", 1.0),
    "kHz": UnitSpec("frequency", "Hz", 1e3),
    "MHz": UnitSpec("frequency", "Hz", 1e6),
    "GHz": UnitSpec("frequency", "Hz", 1e9),
    "rad/s": UnitSpec("angular_freq", "rad/s", 1.0),
    # Chemistry & Density
    "mol": UnitSpec("amount", "mol", 1.0),
    "mmol": UnitSpec("amount", "mol", 1e-3),
    "kg/mol": UnitSpec("molar_mass", "kg/mol", 1.0),
    "g/mol": UnitSpec("molar_mass", "kg/mol", 1e-3),
    "kg/m³": UnitSpec("density", "kg/m³", 1.0),
    "kg/m^3": UnitSpec("density", "kg/m³", 1.0),
    "g/cm³": UnitSpec("density", "kg/m³", 1e3),
    "g/cm^3": UnitSpec("density", "kg/m³", 1e3),
    "g/mL": UnitSpec("density", "kg/m³", 1e3),
    # Momentum
    "kg·m/s": UnitSpec("momentum", "kg·m/s", 1.0),
    # Gas constant
    "J/(mol·K)": UnitSpec("gas_constant", "J/(mol·K)", 1.0),
    "J/(mol*K)": UnitSpec("gas_constant", "J/(mol·K)", 1.0),
}

_WORD_ALIASES: dict[str, str] = {
    "metro": "m", "metros": "m", "meter": "m", "meters": "m",
    "kilómetro": "km", "kilómetros": "km", "kilometro": "km", "kilometros": "km",
    "centímetro": "cm", "centímetros": "cm", "centimetro": "cm", "centimetros": "cm",
    "milímetro": "mm", "milímetros": "mm", "milimetro": "mm", "milimetros": "mm",
    "nanómetro": "nm", "nanómetros": "nm", "nanometro": "nm", "nanometros": "nm",
    "micrómetro": "μm", "micrómetros": "μm",
    "litro": "L", "litros": "L", "mililitro": "mL", "mililitros": "mL",
    "kilogramo": "kg", "kilogramos": "kg", "gramo": "g", "gramos": "g", "miligramo": "mg", "miligramos": "mg",
    "segundo": "s", "segundos": "s", "second": "s", "seconds": "s",
    "milisegundo": "ms", "milisegundos": "ms",
    "minuto": "min", "minutos": "min", "hora": "h", "horas": "h", "día": "d", "días": "d",
    "grado": "°", "grados": "°", "degree": "°", "degrees": "°",
    "radian": "rad", "radián": "rad", "radianes": "rad", "radians": "rad",
    "metro por segundo": "m/s", "metros por segundo": "m/s",
    "kilómetro por hora": "km/h", "kilómetros por hora": "km/h",
    "metros por segundo al cuadrado": "m/s²", "metro por segundo al cuadrado": "m/s²",
    "newton": "N", "newtons": "N",
    "julio": "J", "julios": "J", "joule": "J", "joules": "J", "kilojulio": "kJ", "kilojulios": "kJ",
    "caloría": "cal", "calorías": "cal", "kilocaloría": "kcal", "kilocalorías": "kcal",
    "vatio": "W", "vatios": "W", "watt": "W", "watts": "W", "kilovatio": "kW", "kilovatios": "kW",
    "pascal": "Pa", "pascales": "Pa", "kilopascal": "kPa", "kilopascales": "kPa",
    "atmósfera": "atm", "atmósferas": "atm", "atmosfera": "atm", "atmosferas": "atm",
    "kelvin": "K", "grados celsius": "°C", "grados centígrados": "°C", "celsius": "°C",
    "voltio": "V", "voltios": "V", "volt": "V", "volts": "V",
    "amperio": "A", "amperios": "A", "ampere": "A", "amperes": "A", "miliamperio": "mA", "miliamperios": "mA",
    "ohmio": "Ω", "ohmios": "Ω", "kilohmio": "kΩ", "kilohmios": "kΩ",
    "coulomb": "C", "coulombs": "C", "culombio": "C", "culombios": "C",
    "microcoulomb": "μC", "microcoulombs": "μC", "nanocoulomb": "nC", "nanocoulombs": "nC",
    "faradio": "F", "faradios": "F", "microfaradio": "μF", "microfaradios": "μF",
    "tesla": "T", "teslas": "T",
    "hercio": "Hz", "hercios": "Hz", "hertz": "Hz", "kilohercio": "kHz", "megahercio": "MHz",
    "mol": "mol", "moles": "mol",
}


def lookup_unit(unit: str) -> UnitSpec | None:
    """Resolve a unit token or Spanish unit name into its UnitSpec."""
    if not unit or not unit.strip():
        return None
    cleaned = " ".join(unit.strip().split())
    if cleaned in _EXACT_UNITS:
        return _EXACT_UNITS[cleaned]
    low = cleaned.lower()
    if low in _WORD_ALIASES:
        return _EXACT_UNITS[_WORD_ALIASES[low]]
    # Case-insensitive fallback for multi-character symbols (avoid confusing m=meter vs M, s=sec vs S, etc.)
    for k, spec in _EXACT_UNITS.items():
        if len(k) > 1 and k.lower() == low:
            return spec
    return None


def convert_to_si(value: float, unit: str, *, temperature_delta: bool = False) -> tuple[float, str, str]:
    """Convert `(value, unit)` to SI `(si_value, si_unit, dimension)`.

    If `unit` is empty or dimensionless, returns `(value, '', 'dimensionless')`.
    """
    if not math.isfinite(value):
        raise InterpretationError("El valor numérico debe ser finito.")
    if not unit or not unit.strip():
        return float(value), "", "dimensionless"
    spec = lookup_unit(unit)
    if spec is None:
        # Preserve unknown custom unit cleanly without fabricating a conversion
        return float(value), unit.strip(), "custom"
    if spec.dimension == "temperature":
        if temperature_delta:
            return float(value * spec.scale), "K", "temperature"
        return float((value + spec.offset) * spec.scale), "K", "temperature"
    return float(value * spec.scale), spec.si_unit, spec.dimension


def parse_number_literal(raw: str) -> float:
    text = raw.strip().replace("−", "-").replace(",", ".")
    # Support scientific notation like 3.5e-6 or 3.5×10^-6 or 3.5*10**-6
    sci = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*[×x·*]\s*10\s*(?:\^|\*\*)\s*([+-]?\d+)", text, re.I)
    if sci:
        val = float(sci.group(1)) * (10.0 ** int(sci.group(2)))
    else:
        val = float(text)
    if not math.isfinite(val):
        raise InterpretationError("El número proporcionado no es finito.")
    return val


_DIMENSIONLESS_ALIASES = frozenset({
    "", "1", "dimensionless", "adimensional", "sin unidad", "none", "ninguna",
    "unidad", "unidades", "piezas", "elementos", "casos", "eventos", "veces",
})


def _clean_unit(unit: str) -> str:
    u = " ".join((unit or "").strip().split())
    return "" if u.lower() in _DIMENSIONLESS_ALIASES else u


def parse_measurement(text: str, *, expected_unit: str = "", allow_bare: bool = True) -> tuple[float, str, float, str, str]:
    """Parse a user/quoted measurement like '12 cm', '300 K', '5×10^-6 C', or bare '2.5'.

    Returns `(raw_value, raw_unit, si_value, si_unit, dimension)`.
    """
    expected_unit = _clean_unit(expected_unit)
    cleaned = " ".join(text.strip().split())
    m = re.match(
        r"^([+\-−]?\d+(?:[.,]\d+)?(?:\s*[×x·*]\s*10\s*(?:\^|\*\*)\s*[+\-−]?\d+|[eE][+\-−]?\d+)?)\s*(.*)$",
        cleaned,
    )
    if not m:
        raise InterpretationError(
            f"Escribe un número válido{f' en {expected_unit}' if expected_unit else ''}."
        )
    raw_val = parse_number_literal(m.group(1))
    raw_unit = _clean_unit(m.group(2).strip().rstrip("."))
    if not raw_unit:
        if not allow_bare and expected_unit:
            raise InterpretationError(f"Indica el valor junto con su unidad ({expected_unit}).")
        raw_unit = expected_unit
    si_val, si_unit, dim = convert_to_si(raw_val, raw_unit)
    if expected_unit:
        exp_spec = lookup_unit(expected_unit)
        got_spec = lookup_unit(raw_unit) if raw_unit else None
        if exp_spec and got_spec and exp_spec.dimension != got_spec.dimension:
            raise InterpretationError(
                f"La unidad '{raw_unit}' no coincide con la magnitud esperada ({expected_unit})."
            )
    return raw_val, raw_unit, si_val, si_unit, dim


def extract_measurement_from_quote(
    quote: str,
    *,
    expected_unit: str = "",
    field_name: str = "",
    label: str = "",
    temperature_delta: bool = False,
) -> tuple[float, str, float, str, str]:
    """Extract a single unambiguous measurement from a verbatim prompt quote.

    Supports both direct measurements ('4 μC', '27 °C') and descriptive literal quotes
    ('Un gas ideal de 3 moles', 'agua (n1 = 1.33)', 'partiendo del reposo', 'perpendicularmente').
    Rejects multi-number expressions, matrices, and equations so symbolic data stays symbolic.
    """
    exp_u = _clean_unit(expected_unit)
    cleaned = " ".join(quote.strip().split())
    # 1. Direct measurement
    try:
        raw_v, raw_u, si_v, si_u, dim = parse_measurement(cleaned, expected_unit=exp_u, allow_bare=True)
        if temperature_delta and dim == "temperature":
            si_v, si_u, _ = convert_to_si(raw_v, raw_u, temperature_delta=True)
        return raw_v, raw_u, si_v, si_u, dim
    except InterpretationError:
        pass

    # Do not extract a single scalar from matrices, derivatives, or polynomial/symbolic formulas
    if "[[" in cleaned or "'" in cleaned or re.search(r"[a-zA-Z]\s*(?:\^|\*\*|[²³⁴])", cleaned):
        raise InterpretationError("Cita simbólica o estructurada, no una medición escalar.")

    # 2. Implicit physical qualitative phrases quoted verbatim from the prompt
    low = cleaned.lower()
    if re.search(r"\b(?:reposo|parte\s+del\s+reposo|en\s+reposo)\b", low):
        si_v, si_u, dim = convert_to_si(0.0, exp_u or "m/s")
        return 0.0, exp_u or "m/s", si_v, si_u, dim
    is_angle_field = (
        (lookup_unit(exp_u) is not None and lookup_unit(exp_u).dimension == "angle")
        or any(k in (field_name + " " + label).lower() for k in ("theta", "angle", "ang", "ángulo", "angulo"))
    )
    if is_angle_field:
        if re.search(r"\b(?:perpendicular\w*|ortogonal\w*|ángulo\s+recto)\b", low):
            si_v, si_u, dim = convert_to_si(90.0, "°")
            return 90.0, "°", si_v, si_u, dim
        if re.search(r"\bantiparalel\w*\b", low):
            si_v, si_u, dim = convert_to_si(180.0, "°")
            return 180.0, "°", si_v, si_u, dim
        if re.search(r"\bparalel\w*\b", low):
            si_v, si_u, dim = convert_to_si(0.0, "°")
            return 0.0, "°", si_v, si_u, dim

    # 3. Descriptive literal quote containing exactly ONE numeric literal (ignoring variable subscripts like n1, theta1)
    masked = re.sub(r"\b[a-zA-Z_]+[0-9]+\b", " ", cleaned)
    num_re = re.compile(
        r"(?<![a-zA-Z0-9_.,])([+\-−]?\d+(?:[.,]\d+)?(?:\s*[×x·*]\s*10\s*(?:\^|\*\*)\s*[+\-−]?\d+|[eE][+\-−]?\d+)?)"
        r"(?:\s*([a-zA-Z°ºΩμ/%²³^·*()-]{1,18}))?"
    )
    matches = list(num_re.finditer(masked))
    if len(matches) != 1:
        raise InterpretationError("La cita no contiene una única medición numérica inequívoca.")
    m = matches[0]
    raw_v = parse_number_literal(m.group(1))
    cand_u = _clean_unit((m.group(2) or "").strip(".,;:() "))
    # Accept candidate unit only if it's a recognized unit; otherwise fall back to expected_unit
    chosen_u = cand_u if (cand_u and lookup_unit(cand_u) is not None) else exp_u
    si_v, si_u, dim = convert_to_si(raw_v, chosen_u, temperature_delta=temperature_delta)
    if exp_u:
        exp_spec = lookup_unit(exp_u)
        got_spec = lookup_unit(chosen_u) if chosen_u else None
        if exp_spec and got_spec and exp_spec.dimension != got_spec.dimension:
            # Prefer expected_unit if adjacent word wasn't actually the unit (e.g. 'a' preposition)
            si_v, si_u, dim = convert_to_si(raw_v, exp_u, temperature_delta=temperature_delta)
            chosen_u = exp_u
    return raw_v, chosen_u, si_v, si_u, dim
