"""Bind an explicit scalar equation to the assignments in the original statement."""
from __future__ import annotations

import re

import sympy as sp

from backend.services.openrouter import InterpretationError
from . import scientific, units
from .contracts import Datum, Plan
from .scientific import ComputationPlan, OperationSpec, safe_parse

_NAME = r"[A-Za-z](?:_?\d+)?"
_REQUEST = re.compile(
    rf"\b(?:despeja[r]?|calcula[r]?|halla[r]?|determina|encuentra|resuelve para|valor de|para)"
    rf"\s+({_NAME})(?!\w)(?!\s*[=+*/^−-])", re.I)
_ASSIGNMENT = re.compile(rf"({_NAME})\s*=\s*([+−-]?\d+(?:[.,]\d+)?(?:[eE][+−-]?\d+)?)\s*([a-zA-ZΩµμ°²³/^0-9]*)")
_SPLIT = re.compile(r";|[¿?]|,(?!\d)|(?<!\d),|\.(?!\d)|\b(?:si|con|donde|sabiendo que|dado que|cuando)\b"
                    rf"|\s+y\s+(?={_NAME}\s*=)", re.I)

# Products of base dimensions (length, time, mass, current). Only infer a
# supported unit when *all* terms on both sides agree on a unique dimension.
_DIMS = {
    "": (0,0,0,0), "m": (1,0,0,0), "s": (0,1,0,0), "kg": (0,0,1,0),
    "m/s": (1,-1,0,0), "m/s²": (1,-2,0,0), "m²": (2,0,0,0), "m³": (3,0,0,0),
    "N": (1,-2,1,0), "J": (2,-2,1,0), "W": (2,-3,1,0), "Pa": (-1,-2,1,0),
    "A": (0,0,0,1), "V": (2,-3,1,-1), "Ω": (2,-3,1,-2), "C": (0,1,0,1),
    "Hz": (0,-1,0,0), "N/m": (0,-2,1,0),
}


def _dimension(expr, dimensions):
    if expr.is_number:
        return _DIMS[""]
    if expr.is_Symbol:
        return dimensions[expr.name]
    if expr.is_Pow and expr.exp.is_Rational:
        return tuple(x * expr.exp for x in _dimension(expr.base, dimensions))
    parts = [_dimension(arg, dimensions) for arg in expr.args]
    if expr.is_Mul:
        return tuple(map(sum, zip(*parts)))
    if expr.is_Add and len(set(parts)) == 1:
        return parts[0]
    raise ValueError("Dimensiones incompatibles")


def _unit(lhs, rhs, target, inputs):
    if not any(d.unit for d in inputs.values()):
        return ""
    if any(d.unit not in _DIMS for d in inputs.values()):
        raise InterpretationError("No puedo comprobar esas unidades en un despeje.")
    dims = {k:_DIMS[v.unit] for k,v in inputs.items()}
    possible = []
    for unit, dim in _DIMS.items():
        dims[target] = dim
        try:
            a, b = _dimension(lhs, dims), _dimension(rhs, dims)
        except ValueError:
            continue
        if a == b or lhs == 0 or rhs == 0:
            possible.append(unit)
    if len(possible) != 1:
        raise InterpretationError("La ecuación y sus unidades no determinan una magnitud compatible.")
    return possible[0]


def _products(expression, names):
    # Expand ma or IR only when the factors are independently identified.
    def expand(m):
        token = m.group()
        if token not in names and token not in scientific.SAFE_FUNCTIONS and token not in scientific.SAFE_CONSTANTS:
            if all(c in names for c in token):
                return "*".join(token)
        return token
    return re.sub(r"[a-zA-Z]{2,}", expand, expression)


def explicit_plan(text, subject, level, *, selected=None, provenance=None):
    """One equation plus named scalar data. Leave systems and calculus to their own planners."""
    if text.count("=") < 2 or re.search(r"\b(?:sistema|deriva\w*|integral|diferencial|límite)\b|[\[\]']",text,re.I):
        return None
    asked = set(_REQUEST.findall(text))
    clauses = [s.strip() for s in _SPLIT.split(text) if "=" in s]
    assignments, equations = {}, []
    for clause in clauses:
        if clause.count("=") != 1:
            return None
        clause = _REQUEST.sub("",clause).strip(" :")
        clause = re.sub(r"^(?:(?:en|de|la|el|fórmula|ecuación|resuelve|despeja|dada|sea|datos|para)\b[\s:]+)+",
                        "", clause, flags=re.I)
        match = _ASSIGNMENT.fullmatch(clause)
        if not match:
            equations.append(clause)
            continue
        name, number, unit = match.groups()
        if name in assignments:
            raise InterpretationError(f"Hay varios valores para {name}.")
        assignments[name] = (number, unit, clause)
    # A juxtaposed variable can look like a unit (x = 2y). Only expand it
    # if the symbol is also explicitly assigned or requested.
    if not equations and len(assignments) >= 2:
        products = [k for k,(_,unit,_) in assignments.items()
                    if unit in (set(assignments) | asked) and (k in asked or not units.lookup_unit(unit))]
        if len(products) == 1:
            equations.append(assignments.pop(products[0])[2])
    if len(equations) != 1 or not assignments:
        return None
    source = equations[0]
    # A sentence introducing a list of parameters is not an equation.
    if re.search(r"[a-zA-Z]{2,}\s+[a-zA-Z]+", source):
        return None
    if not re.fullmatch(r"[A-Za-z0-9_ .,+*/^()=×·÷²³√−-]+", source):
        return None
    if len(asked) > 1:
        raise InterpretationError("Indica qué símbolo deseas despejar.")
    names = set(assignments) | asked
    formula = _products(source, names)
    lhs, rhs = (safe_parse(side) for side in formula.split("="))
    symbols = {s.name for s in (lhs.free_symbols | rhs.free_symbols)}
    if not set(assignments) <= symbols:
        raise InterpretationError("Hay datos asignados a símbolos ajenos a la igualdad.")
    free = symbols - set(assignments)
    if asked and not asked <= free:
        raise InterpretationError("La incógnita solicitada no figura en la ecuación o ya tiene un valor.")
    if len(free) != 1:
        raise InterpretationError("Se requiere una sola incógnita libre. Revisa los datos de " + ", ".join(sorted(free)) + ".")
    target = free.pop()
    inputs = {}
    for k,(number, unit, quote) in assignments.items():
        _, _, value, si, dimension = units.parse_measurement(number + " " + unit)
        if dimension == "custom":
            raise InterpretationError(f"No se reconoce la unidad de {k}.")
        inputs[k] = Datum(label=k, value=value, unit=si, evidence=quote)
    output = _unit(lhs, rhs, target, inputs)
    domain = "physics" if any(i.unit for i in inputs.values()) else "math"
    if subject not in ("auto",domain):
        raise InterpretationError("La materia seleccionada no corresponde al despeje.")
    if selected is not None:
        # No model-provided value or expression becomes a new source of data.
        if selected.target.strip() not in ("", "answer", target):
            raise InterpretationError("La incógnita elegida no coincide con la pregunta.")
        if selected.tool == "general_solver":
            strategy = selected.strategy
            if not strategy or len(strategy.operations)!=1 or strategy.subject!=domain:
                raise InterpretationError("El despeje requiere una operación compatible con la ecuación.")
            op = strategy.operations[0]
            if (op.kind != "solve_equation" or op.variable != target or strategy.targets != [op.id]
                    or (op.output_unit and op.output_unit != output)):
                raise InterpretationError("La operación propuesta no coincide con la incógnita y sus unidades.")
            if not same_equation(op.expression, lhs, rhs, names):
                raise InterpretationError("La operación propuesta cambia la ecuación original.")
        if len({item.field for item in selected.data}) != len(selected.data):
            raise InterpretationError("El plan contiene datos duplicados.")
        cited = False
        for item in selected.data:
            quote = item.quote.strip()
            if same_equation(quote, lhs, rhs, names):
                cited = True
                continue
            if item.field not in inputs or quote not in {inputs[item.field].evidence, assignments[item.field][0],
                                                          inputs[item.field].evidence.split("=",1)[1].strip()}:
                raise InterpretationError("La cita no corresponde a una asignación de la ecuación.")
        if not cited and selected.tool != "general_solver":
            raise InterpretationError("El modelo no citó la igualdad completa.")
    comp = ComputationPlan(
        discipline="Álgebra", topic=f"Despeje de {target}", method="Sustitución de datos y despeje simbólico.",
        operations=[OperationSpec(kind="solve_equation", id="answer", title=f"Solución para {target}",
                                  formula=source, expression=formula, variable=target, output_unit=output,
                                  explanation="Sustituye los datos y comprueba el resultado en ambos miembros.")],
        targets=["answer"], assumptions=["Se buscan soluciones reales."],
    )
    return Plan(subject=domain,tool="general_solver",topic=comp.topic,method=comp.method,level=level,
                inputs=inputs,unknowns=comp.targets,assumptions=comp.assumptions,discipline=comp.discipline,
                strategy=comp.model_dump(),**(provenance or {"interpreter":"local"}))


def same_equation(quote, lhs, rhs, names):
    if quote.count("=") != 1:
        return False
    try:
        left,right = (safe_parse(side) for side in _products(quote,names).split("="))
    except InterpretationError:
        return False
    return (left,right) in ((lhs,rhs),(rhs,lhs))
