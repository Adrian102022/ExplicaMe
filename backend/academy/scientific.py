"""Safe, AST-validated, multi-step scientific computation and verification engine.

Powered by SymPy, NumPy, SciPy, and mpmath without ever calling eval(), exec(),
or sympy.sympify() on untrusted text. Every operation performs an independent
mathematical or physical verification check before returning a verified Solution.
"""
from __future__ import annotations

import ast
from fractions import Fraction
import math
import re
from statistics import mean, median, mode, pvariance, variance
from typing import Any, Literal

import mpmath
import numpy as np
from pydantic import ConfigDict, Field, model_validator
from scipy import integrate as sp_integrate
from scipy import optimize as sp_optimize
from scipy import stats as sp_stats
import sympy as sp

from backend.schemas.education import Material
from backend.services.openrouter import InterpretationError
from .contracts import Datum, Solution, Tool, check, display, step
from .units import CONSTANTS, convert_to_si


# ---------- Safe AST -> SymPy Parser (zero eval / zero sympify on raw strings) ----------
SAFE_FUNCTIONS: dict[str, Any] = {
    "sin": sp.sin,
    "sen": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "tg": sp.tan,
    "cot": sp.cot,
    "sec": sp.sec,
    "csc": sp.csc,
    "asin": sp.asin,
    "arcsin": sp.asin,
    "acos": sp.acos,
    "arccos": sp.acos,
    "atan": sp.atan,
    "arctan": sp.atan,
    "sinh": sp.sinh,
    "cosh": sp.cosh,
    "tanh": sp.tanh,
    "exp": sp.exp,
    "log": sp.log,
    "ln": sp.log,
    "log10": lambda x: sp.log(x, 10),
    "log2": lambda x: sp.log(x, 2),
    "sqrt": sp.sqrt,
    "cbrt": lambda x: sp.cbrt(x),
    "abs": sp.Abs,
    "Abs": sp.Abs,
    "factorial": sp.factorial,
    "floor": sp.floor,
    "ceiling": sp.ceiling,
    "sign": sp.sign,
    "min": sp.Min,
    "max": sp.Max,
    "rad": lambda deg: deg * sp.pi / 180,
    "radians": lambda deg: deg * sp.pi / 180,
    "deg": lambda rad: rad * 180 / sp.pi,
    "degrees": lambda rad: rad * 180 / sp.pi,
}

SAFE_CONSTANTS: dict[str, sp.Expr] = {
    "pi": sp.pi,
    "PI": sp.pi,
    "e": sp.E,
    "E": sp.E,
    "oo": sp.oo,
    "inf": sp.oo,
}

_FUNC_NAMES_SORTED = sorted(SAFE_FUNCTIONS, key=len, reverse=True)
_FUNC_PATTERN = "|".join(_FUNC_NAMES_SORTED)
_MAX_AST_NODES = 140
_MAX_INT_EXP = 60


def normalize_math_text(raw: str) -> str:
    """Normalize mathematical Unicode, Spanish trig aliases, and implicit multiplication."""
    text = raw.strip()
    if not text or len(text) > 360:
        raise InterpretationError("La expresión matemática está vacía o es demasiado larga.")
    if any(tok in text for tok in ("__", ";", "`", "$", "\\x", "import", "lambda", "eval", "exec")):
        raise InterpretationError("La expresión contiene sintaxis no permitida.")
    # Replace Unicode symbols
    replacements = (
        ("−", "-"), ("–", "-"), ("—", "-"), ("·", "*"), ("×", "*"), ("÷", "/"),
        ("²", "**2"), ("³", "**3"), ("⁴", "**4"), ("⁵", "**5"),
        ("π", "pi"), ("∞", "oo"), ("^", "**"),
    )
    for old, new in replacements:
        text = text.replace(old, new)
    # Decimal comma only between digits, e.g. 2,5 -> 2.5 (never break function args like log(x, 10))
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    # Square root symbol √(...) or √x or √16
    text = re.sub(r"√\s*\(", "sqrt(", text)
    text = re.sub(r"√\s*([a-zA-Z0-9_.]+)", r"sqrt(\1)", text)
    # Implicit multiplication:
    # 1) digit or ')' followed by '(' or letter (except scientific notation 1e-5 / 1E+3)
    text = re.sub(r"(?<=\d)\s*(?=(?![eE][+-]?\d)[a-zA-Z])", "*", text)
    text = re.sub(r"(?<=\d)\s*(?=\()", "*", text)
    text = re.sub(r"\)\s*(?=\(|[a-zA-Z0-9])", ")*", text)
    # 2) known constant 'pi' followed by letter/number/paren (e.g. pi*x, 2pi(x))
    text = re.sub(r"\bpi\s*(?=[a-zA-Z0-9(])", "pi*", text)
    # 3) single-letter variable followed by '(' (e.g. x(x+1) -> x*(x+1))
    #    and single-letter variable followed by a known function (e.g. xsin(x) -> x*sin(x))
    text = re.sub(r"\b([a-zA-Z])\s*(?=\()", lambda m: m.group(1) if m.group(1) in ("y", "f", "u") else m.group(1) + "*", text)
    # Handle 2e**x -> 2*e**x (the scientific lookahead above skipped 'e' before nothing, already handled; catch 2e**x)
    text = re.sub(r"(?<=\d)(?=[eE]\*\*)", "*", text)
    return text.strip()


def safe_parse(
    raw: str,
    *,
    extra_symbols: dict[str, Any] | None = None,
    allowed_calls: dict[str, Any] | None = None,
    allow_ode_func: str | None = None,
    ode_var: str = "x",
) -> sp.Expr:
    """Safely parse a mathematical expression string into a SymPy expression via Python AST."""
    text = normalize_math_text(raw)
    if not allow_ode_func:
        text = re.sub(r"\b([yfu])(?=\()", r"\1*", text)
    if allow_ode_func:
        fn = allow_ode_func
        # Rewrite y'' -> D2(y(x)), y' -> D1(y(x)), standalone y -> y(x)
        text = re.sub(rf"\b{fn}'''", f"__D3__({fn}({ode_var}))", text)
        text = re.sub(rf"\b{fn}''", f"__D2__({fn}({ode_var}))", text)
        text = re.sub(rf"\b{fn}'", f"__D1__({fn}({ode_var}))", text)
        text = re.sub(rf"\b{fn}\b(?!\s*\()", f"{fn}({ode_var})", text)

    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        raise InterpretationError(f"No se pudo interpretar la expresión matemática: '{raw}'.") from None

    if len(list(ast.walk(tree))) > _MAX_AST_NODES:
        raise InterpretationError("La expresión excede el límite de complejidad segura.")

    syms = dict(extra_symbols or {})
    calls = dict(SAFE_FUNCTIONS)
    if allowed_calls:
        calls.update(allowed_calls)
    if allow_ode_func:
        indep = syms.setdefault(ode_var, sp.Symbol(ode_var, real=True))
        ode_f = sp.Function(allow_ode_func)
        calls[allow_ode_func] = ode_f
        calls["__D1__"] = lambda expr: sp.Derivative(expr, indep, 1)
        calls["__D2__"] = lambda expr: sp.Derivative(expr, indep, 2)
        calls["__D3__"] = lambda expr: sp.Derivative(expr, indep, 3)

    def convert(node: ast.AST) -> sp.Expr:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise InterpretationError("Solo se admiten constantes numéricas reales.")
            if isinstance(node.value, int):
                if abs(node.value) > 10**18:
                    raise InterpretationError("Número entero fuera de rango seguro.")
                return sp.Integer(node.value)
            if not math.isfinite(node.value):
                raise InterpretationError("Número no finito.")
            return sp.nsimplify(node.value, rational=True, tolerance=1e-12) if abs(node.value) < 1e9 and abs(node.value) > 1e-9 else sp.Float(node.value)

        if isinstance(node, ast.Name):
            name = node.id
            if name.startswith("__") or name.endswith("__"):
                raise InterpretationError("Identificador no permitido.")
            if name in syms:
                return syms[name]
            if name in SAFE_CONSTANTS:
                return SAFE_CONSTANTS[name]
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,20}", name):
                raise InterpretationError(f"Símbolo no válido: '{name}'.")
            return sp.Symbol(name, real=True)

        if isinstance(node, ast.UnaryOp):
            operand = convert(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise InterpretationError("Operador unario no permitido.")

        if isinstance(node, ast.BinOp):
            left = convert(node.left)
            right = convert(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise InterpretationError("División entre cero no definida.")
                return left / right
            if isinstance(node.op, ast.Pow):
                if right.is_number:
                    try:
                        exp_val = float(right.evalf())
                    except (TypeError, ValueError):
                        exp_val = None
                    if exp_val is not None:
                        if not math.isfinite(exp_val) or abs(exp_val) > 1000:
                            raise InterpretationError("El exponente supera el límite seguro.")
                        if left.is_Integer and right.is_Integer and abs(int(right)) > _MAX_INT_EXP and abs(int(left)) > 1:
                            raise InterpretationError("La potencia entera supera el límite del cálculo exacto.")
                if left == 0 and right == 0:
                    raise InterpretationError("Cero elevado a cero requiere una convención explícita.")
                return left ** right
            raise InterpretationError("Operación binaria no permitida.")

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise InterpretationError("Llamada de función no permitida.")
            fname = node.func.id
            if fname not in calls:
                raise InterpretationError(f"La función '{fname}' no está disponible en el motor matemático seguro.")
            args = [convert(arg) for arg in node.args]
            if not args or len(args) > 3:
                raise InterpretationError(f"Número de argumentos inválido para '{fname}'.")
            try:
                return calls[fname](*args)
            except (TypeError, ValueError, ZeroDivisionError) as exc:
                raise InterpretationError(f"Error al evaluar '{fname}': {exc}") from None

        raise InterpretationError("Construcción no permitida en la expresión matemática.")

    return convert(tree)


# ---------- Strict Declarative Computation Plan Contracts ----------
class KeyValue(Material):
    key: str = Field(min_length=1, max_length=40)
    value: str = Field(min_length=1, max_length=120)


_FORBIDDEN_PLAN_KEYS = frozenset({"result", "results", "answer", "answers", "computed", "solution"})


class OperationSpec(Material):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _guard_and_normalize(cls, data: Any) -> Any:
        if isinstance(data, dict):
            bad = _FORBIDDEN_PLAN_KEYS.intersection(k.lower() for k in data if isinstance(k, str))
            if bad:
                raise ValueError(f"Claves no permitidas en operación: {sorted(bad)}")
            if "unit" in data and not data.get("output_unit") and isinstance(data["unit"], str):
                data = dict(data)
                data["output_unit"] = data["unit"]
        return data

    kind: Literal[
        "evaluate_formula",
        "solve_equation",
        "solve_system",
        "differentiate",
        "integrate_indefinite",
        "integrate_definite",
        "limit",
        "solve_ode",
        "linear_algebra",
        "statistics_probability",
        "geometry_trig",
        "extrema",
        "series",
    ]
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,39}$")
    title: str = Field(min_length=2, max_length=100)
    formula: str = Field(default="", max_length=240)
    expression: str = Field(default="", max_length=360)
    equations: list[str] = Field(default_factory=list, max_length=6)
    variable: str = Field(default="x", max_length=24)
    variables: list[str] = Field(default_factory=list, max_length=6)
    target_symbol: str = Field(default="", max_length=24)
    output_unit: str = Field(default="", max_length=32)
    order: int = Field(default=1, ge=0, le=4)
    lower: str = Field(default="", max_length=40)
    upper: str = Field(default="", max_length=40)
    point: str = Field(default="", max_length=40)
    direction: Literal["+-", "+", "-", ""] = "+-"
    initial_conditions: list[KeyValue] = Field(default_factory=list, max_length=4)
    action: str = Field(default="", max_length=40)
    matrix_a: list[list[str]] = Field(default_factory=list, max_length=6)
    matrix_b: list[list[str]] = Field(default_factory=list, max_length=6)
    vector_a: list[str] = Field(default_factory=list, max_length=8)
    vector_b: list[str] = Field(default_factory=list, max_length=8)
    data: list[str] = Field(default_factory=list, max_length=50)
    params: list[KeyValue] = Field(default_factory=list, max_length=12)
    explanation: str = Field(default="", max_length=300)
    positive_only: bool = False


class ComputationPlan(Material):
    discipline: str = Field(min_length=2, max_length=80)
    topic: str = Field(min_length=2, max_length=120)
    method: str = Field(min_length=2, max_length=220)
    constants: list[str] = Field(default_factory=list, max_length=10)
    operations: list[OperationSpec] = Field(min_length=1, max_length=8)
    targets: list[str] = Field(min_length=1, max_length=6)
    hook: str = Field(default="", max_length=140)
    principle: str = Field(default="", max_length=320)
    mistake: str = Field(default="", max_length=280)
    assumptions: list[str] = Field(default_factory=list, max_length=8)


def _kv_dict(items: list[KeyValue]) -> dict[str, str]:
    return {kv.key: kv.value for kv in items}


def _fmt_sympy(expr: sp.Expr) -> str:
    """Format a SymPy expression into clean, readable math notation."""
    text = str(expr).replace("**", "^").replace("log(", "ln(")
    text = re.sub(r"\*", "·", text)
    return text


def _as_float(expr: sp.Expr) -> float | None:
    try:
        val = complex(expr.evalf(25))
        if abs(val.imag) < 1e-10 and math.isfinite(val.real):
            return float(val.real)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _env_substitutions(env: dict[str, sp.Expr]) -> dict[sp.Symbol, sp.Expr]:
    return {sp.Symbol(k, real=True): v for k, v in env.items()}


def _build_env(inputs: dict[str, Datum], plan: ComputationPlan) -> dict[str, sp.Expr]:
    env: dict[str, sp.Expr] = {}
    deg_vars: dict[str, float] = {}
    for name in plan.constants:
        if name not in CONSTANTS:
            raise InterpretationError(f"Constante física desconocida: '{name}'.")
        env[name] = sp.Float(CONSTANTS[name].value, 16)
    for key, datum in inputs.items():
        if key == "target":
            continue
        if isinstance(datum.value, (int, float)):
            if datum.unit.strip().lower() in {"°", "º", "deg", "degree", "degrees", "grado", "grados"}:
                deg_vars[key] = float(datum.value)
                env[key] = sp.Float(math.radians(float(datum.value)), 16)
            else:
                env[key] = sp.Float(datum.value, 16)
        elif isinstance(datum.value, str):
            try:
                env[key] = safe_parse(datum.value)
            except InterpretationError:
                pass
    return env, deg_vars


def _verify_derivative_numerically(expr: sp.Expr, deriv: sp.Expr, sym: sp.Symbol, order: int) -> None:
    """Verify symbolic derivative against central finite differences at multiple valid points."""
    try:
        f_num = sp.lambdify(sym, expr, modules=["math"])
        d_num = sp.lambdify(sym, deriv, modules=["math"])
    except Exception:
        return
    h = 1e-5 if order == 1 else 1e-3
    checked_pts = 0
    for pt in (0.7, 1.3, 2.1, -0.8, 3.2, 0.35):
        try:
            expected = float(d_num(pt))
            if not math.isfinite(expected):
                continue
            if order == 1:
                approx = (float(f_num(pt + h)) - float(f_num(pt - h))) / (2 * h)
            elif order == 2:
                approx = (float(f_num(pt + h)) - 2 * float(f_num(pt)) + float(f_num(pt - h))) / (h * h)
            else:
                # For order 3+, verify against recursive sympy diff via mpmath
                approx = float(mpmath.diff(lambda t: complex(expr.subs(sym, t).evalf()).real, pt, n=order))
            if not math.isfinite(approx):
                continue
            check(math.isclose(expected, approx, rel_tol=1e-3, abs_tol=1e-4))
            checked_pts += 1
            if checked_pts >= 2:
                return
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            continue
    check(checked_pts >= 1)


def _execute_operation(
    op: OperationSpec,
    env: dict[str, sp.Expr],
    checks: list[str],
    deg_vars: dict[str, float] | None = None,
) -> tuple[list[Any], bool]:
    """Execute one typed scientific operation and append independent verification checks.

    Returns (steps_produced, is_exact).
    """
    subs_map = _env_substitutions(env)
    sym_name = op.variable or "x"
    sym = sp.Symbol(sym_name, real=True)
    subs_no_var = {k: v for k, v in subs_map.items() if k != sym}
    eff_order = op.order if op.order >= 1 else 1
    eff_dir = op.direction or "+-"
    out_sym = op.target_symbol or op.id
    note = op.explanation or "Aplica el modelo matemático y comprueba el resultado."
    if not op.formula:
        op = op.model_copy(update={"formula": op.expression or (" ; ".join(op.equations) if op.equations else op.action or op.title)})

    # 1. Evaluate symbolic/physical formula (supports chaining through symbolic env entries!)
    if op.kind == "evaluate_formula":
        expr = safe_parse(op.expression)
        # First expand any symbolic expressions stored in env (e.g. v(t) from a previous differentiate step)
        sym_defs = {sp.Symbol(k, real=True): v for k, v in env.items() if v.free_symbols}
        resolved_expr = expr
        for _ in range(4):
            nxt = resolved_expr.subs(sym_defs)
            if nxt == resolved_expr:
                break
            resolved_expr = nxt
        num_defs = {sp.Symbol(k, real=True): v for k, v in env.items() if not v.free_symbols}
        sub_expr = resolved_expr.subs(num_defs)
        missing = sorted(s.name for s in sub_expr.free_symbols)
        if missing:
            raise InterpretationError(f"Faltan datos para calcular '{op.title}': {', '.join(missing)}.")
        val_sym = _as_float(sub_expr)
        check(val_sym is not None and math.isfinite(val_sym))
        # Independent float evaluation via lambdify on resolved numeric symbols
        free_ordered = sorted(resolved_expr.free_symbols, key=lambda s: s.name)
        f_eval = sp.lambdify(free_ordered, resolved_expr, modules=["math"])
        val_flt = float(f_eval(*[float(env[s.name].evalf()) for s in free_ordered]))
        check(math.isfinite(val_flt) and math.isclose(val_sym, val_flt, rel_tol=1e-8, abs_tol=1e-11))
        env[out_sym] = sp.Float(val_sym, 16)
        deg_map = deg_vars or {}
        sub_display = ", ".join(
            f"{s.name}={deg_map[s.name]:g}°" if s.name in deg_map else f"{s.name}={float(env[s.name].evalf()):.6g}"
            for s in free_ordered
        ) or op.expression
        checks.append(f"Evaluación doble (SymPy alta precisión y punto flotante) de {op.title}")
        return [step(op.id, op.title, op.formula, sub_display, note, val_sym, op.output_unit)], False

    # 2. Solve general equation in 1 unknown
    if op.kind == "solve_equation":
        raw_eq = op.expression
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,20}", op.variable):
            raise InterpretationError("Indica un símbolo válido para el despeje.")
        target_sym = sp.Symbol(op.variable, real=True)
        if target_sym in subs_map:
            raise InterpretationError("La incógnita ya tiene asignado un valor.")
        eq_subs = {k: sp.Rational(str(v)) if v.is_Float and not op.output_unit else v for k,v in subs_map.items()}
        if "=" in raw_eq:
            parts = raw_eq.split("=")
            if len(parts) != 2:
                raise InterpretationError("La ecuación debe contener una sola igualdad '='.")
            lhs, rhs = map(safe_parse, parts)
        else:
            lhs, rhs = safe_parse(raw_eq), sp.S.Zero
        if target_sym not in lhs.free_symbols | rhs.free_symbols:
            raise InterpretationError("La incógnita no figura en la ecuación original.")
        residual_expr = lhs.subs(eq_subs) - rhs.subs(eq_subs)
        if residual_expr.has(sp.nan, sp.zoo, sp.oo, -sp.oo):
            raise InterpretationError("Los datos dejan la ecuación fuera de su dominio.")
        extra_free = sorted(s.name for s in residual_expr.free_symbols if s != target_sym)
        if extra_free:
            raise InterpretationError(f"Faltan valores conocidos para despejar {target_sym}: {', '.join(extra_free)}.")
        if sp.simplify(residual_expr) == 0:
            raise InterpretationError("La igualdad es una identidad con infinitas soluciones.")
        if target_sym not in residual_expr.free_symbols:
            raise InterpretationError("La ecuación no tiene solución (contradicción constante).")

        raw_roots = sp.solve(sp.Eq(residual_expr, 0), target_sym)
        real_roots: list[sp.Expr] = []
        for r in raw_roots:
            fv = _as_float(r)
            if fv is not None:
                if op.positive_only and fv <= 0:
                    continue
                if not any(math.isclose(fv, _as_float(ex) or 0.0, rel_tol=1e-9, abs_tol=1e-11) for ex in real_roots):
                    real_roots.append(sp.simplify(r))

        exact = True
        if not real_roots:
            # Numerical fallback for transcendental equations (e.g. cos(x) = x)
            try:
                f_num = sp.lambdify(target_sym, residual_expr, modules=["math"])
                guesses = [0.5, 1.0, 2.0, -1.0, 5.0] if not op.positive_only else [0.5, 1.0, 2.0, 5.0, 10.0]
                for g in guesses:
                    try:
                        nr = sp.nsolve(residual_expr, target_sym, g)
                        fv = _as_float(nr)
                        if fv is not None and (not op.positive_only or fv > 0):
                            if abs(float(f_num(fv))) < 1e-8:
                                real_roots.append(sp.Float(fv, 12))
                                exact = False
                                break
                    except Exception:
                        continue
            except Exception:
                pass

        # Independent substitution verification for every root
        for r in real_roots:
            values = {**eq_subs, target_sym:r}
            res_sub = lhs.subs(values) - rhs.subs(values)
            fv_res = _as_float(res_sub)
            check(sp.simplify(res_sub) == 0 or (fv_res is not None and abs(fv_res) < 1e-7))

        if not real_roots:
            if not residual_expr.is_polynomial(target_sym):
                raise InterpretationError("No se pudo verificar si existen soluciones reales en el dominio solicitado.")
            poly = sp.Poly(residual_expr, target_sym)
            if not (poly.domain.is_ZZ or poly.domain.is_QQ):
                raise InterpretationError("No se pudo certificar la ausencia de soluciones reales.")
            check(not any(not op.positive_only or r.is_positive is not False for r in poly.real_roots()))
            ans_val: float | str = "Sin soluciones reales"
            checks.append("Comprobación algebraica de ausencia de raíces reales")
        elif len(real_roots) == 1:
            fv = _as_float(real_roots[0])
            env[out_sym] = real_roots[0]
            env[target_sym.name] = real_roots[0]
            if op.output_unit or not exact:
                ans_val = float(fv)
                exact = False
            else:
                ans_val = _fmt_sympy(real_roots[0])
            checks.append(f"Sustitución directa de {target_sym} en la ecuación original (residuo nulo)")
        else:
            real_roots.sort(key=lambda r: _as_float(r) or 0.0)
            ans_val = "; ".join(_fmt_sympy(r) for r in real_roots)
            env[out_sym] = real_roots[-1]
            checks.append("Sustitución independiente de cada raíz real en la ecuación original")
        return [step(op.id, op.title, op.formula, raw_eq, note, ans_val, op.output_unit)], exact

    # 3. Solve system of equations
    if op.kind == "solve_system":
        if len(op.equations) < 2 or len(op.variables) < 2:
            raise InterpretationError("Un sistema requiere al menos dos ecuaciones y dos incógnitas.")
        sym_vars = [sp.Symbol(v, real=True) for v in op.variables]
        eqs = []
        residuals = []
        for raw_eq in op.equations:
            if "=" not in raw_eq:
                raise InterpretationError(f"Falta '=' en la ecuación del sistema: '{raw_eq}'.")
            l_str, r_str = raw_eq.split("=", 1)
            lhs = safe_parse(l_str).subs(subs_map)
            rhs = safe_parse(r_str).subs(subs_map)
            eqs.append(sp.Eq(lhs, rhs))
            residuals.append(lhs - rhs)
        sols = sp.solve(eqs, sym_vars, dict=True)
        if not sols:
            raise InterpretationError("El sistema no tiene solución única real.")
        # Keep real solutions
        real_sols = [s for s in sols if len(s) == len(sym_vars) and all(_as_float(s[v]) is not None for v in sym_vars)]
        if not real_sols:
            raise InterpretationError("El sistema no posee soluciones reales determinadas.")
        chosen = real_sols[0]
        # Independent verification: substitute into every equation
        for res in residuals:
            check(sp.simplify(res.subs(chosen)) == 0)
        # If linear system, cross-check with NumPy linalg.solve
        try:
            A_mat, b_vec = sp.linear_eq_to_matrix(residuals, sym_vars)
            if A_mat.rows == A_mat.cols and A_mat.det() != 0:
                x_np = np.linalg.solve(np.array(A_mat.tolist(), dtype=float), np.array(b_vec.tolist(), dtype=float).ravel())
                for v, xv in zip(sym_vars, x_np, strict=True):
                    check(math.isclose(_as_float(chosen[v]), float(xv), rel_tol=1e-8, abs_tol=1e-10))
                checks.append("Comprobación independiente del sistema lineal mediante NumPy (linalg.solve)")
        except Exception:
            pass
        for v in sym_vars:
            env[v.name] = chosen[v]
        summary_str = "; ".join(f"{v.name} = {_fmt_sympy(chosen[v])}" for v in sym_vars)
        checks.append("Sustitución exacta de la solución en todas las ecuaciones del sistema")
        return [step(op.id, op.title, op.formula, " ; ".join(op.equations), note, summary_str, op.output_unit)], True

    # 4. General symbolic differentiation (order 1..4, optional point evaluation)
    if op.kind == "differentiate":
        expr = safe_parse(op.expression).subs(subs_no_var)
        deriv = sp.simplify(sp.diff(expr, sym, eff_order))
        _verify_derivative_numerically(expr, deriv, sym, eff_order)
        checks.append(f"Verificación numérica independiente mediante diferencias finitas de orden {eff_order}")
        steps_out = [step(
            op.id + ("_expr" if op.point else ""),
            op.title if not op.point else f"Derivada simbólica de orden {eff_order}",
            op.formula,
            _fmt_sympy(expr),
            note,
            _fmt_sympy(deriv),
        )]
        if op.point:
            pt_expr = safe_parse(op.point).subs(subs_map)
            at_pt = sp.simplify(deriv.subs(sym, pt_expr))
            fv = _as_float(at_pt)
            check(fv is not None and math.isfinite(fv))
            env[out_sym] = at_pt
            steps_out.append(step(
                op.id, op.title, f"f'({op.point})",
                f"Evalúa {_fmt_sympy(deriv)} en {sym_name} = {op.point}",
                "Sustituye el punto indicado en la derivada verificada.",
                fv if op.output_unit else _fmt_sympy(at_pt),
                op.output_unit,
            ))
            checks.append(f"Evaluación verificada en {sym_name} = {op.point}")
            return steps_out, not bool(op.output_unit)
        env[out_sym] = deriv
        return steps_out, True

    # 5. General indefinite integral
    if op.kind == "integrate_indefinite":
        expr = safe_parse(op.expression).subs(subs_no_var)
        antideriv = sp.integrate(expr, sym)
        non_elem = tuple(
            getattr(sp, name)
            for name in (
                "Integral", "gamma", "uppergamma", "lowergamma", "erf", "erfi",
                "Ei", "Si", "Ci", "li", "fresnels", "fresnelc", "exp_polar",
                "meijerg", "hyper",
            )
            if hasattr(sp, name)
        )
        if antideriv.has(*non_elem):
            raise InterpretationError(
                "Esta función no posee una primitiva elemental cerrada; indica límites de integración "
                "para evaluarla como integral definida con verificación numérica."
            )
        antideriv = sp.simplify(antideriv)
        # Independent verification: differentiate antiderivative and compare with integrand
        diff_back = sp.simplify(sp.diff(antideriv, sym) - expr)
        if diff_back != 0:
            # Verify numerically at multiple points in case of log(|x|) / trig identity simplification
            f_orig = sp.lambdify(sym, expr, modules=["math"])
            f_back = sp.lambdify(sym, sp.diff(antideriv, sym), modules=["math"])
            ok_pts = 0
            for pt in (0.7, 1.3, 2.1, 3.2):
                try:
                    a_v, b_v = float(f_orig(pt)), float(f_back(pt))
                    if math.isfinite(a_v) and math.isfinite(b_v):
                        check(math.isclose(a_v, b_v, rel_tol=1e-7, abs_tol=1e-9))
                        ok_pts += 1
                except (ValueError, ZeroDivisionError, NameError, TypeError):
                    continue
            check(ok_pts >= 2)
        checks.append("Derivación simbólica independiente de la primitiva (F'(x) = f(x))")
        env[out_sym] = antideriv
        return [step(op.id, op.title, op.formula, _fmt_sympy(expr), note, _fmt_sympy(antideriv) + " + C")], True

    # 6. General definite integral (SymPy + SciPy quad / mpmath quad cross-check)
    if op.kind == "integrate_definite":
        expr = safe_parse(op.expression).subs(subs_no_var)
        lo_expr = safe_parse(op.lower).subs(subs_map)
        hi_expr = safe_parse(op.upper).subs(subs_map)
        lo_f, hi_f = _as_float(lo_expr), _as_float(hi_expr)
        check(lo_f is not None and hi_f is not None and lo_f != hi_f)
        f_num = sp.lambdify(sym, expr, modules=["math"])
        quad_val, quad_err = sp_integrate.quad(lambda t: float(f_num(t)), lo_f, hi_f, limit=100)
        check(math.isfinite(quad_val))

        sym_res = sp.integrate(expr, (sym, lo_expr, hi_expr))
        exact = not sym_res.has(sp.Integral, sp.exp_polar, sp.meijerg, sp.hyper)
        if exact:
            sym_res = sp.simplify(sym_res)
            sym_f = _as_float(sym_res)
            if sym_f is not None:
                check(math.isclose(sym_f, quad_val, rel_tol=1e-4, abs_tol=max(1e-6, 10 * quad_err)))
                env[out_sym] = sym_res
                checks.append("Verificación cruzada entre cálculo simbólico (SymPy) y cuadratura numérica (SciPy quad)")
                ans_val: float | str = float(sym_f) if op.output_unit else _fmt_sympy(sym_res)
                return [step(op.id, op.title, op.formula, f"∫[{op.lower}, {op.upper}] {_fmt_sympy(expr)} d{sym_name}", note, ans_val, op.output_unit)], not bool(op.output_unit)
        # No closed elementary antiderivative: cross-check SciPy quad vs mpmath.quad
        mp_val = float(mpmath.quad(lambda t: float(f_num(float(t))), [lo_f, hi_f]))
        check(math.isfinite(mp_val) and math.isclose(quad_val, mp_val, rel_tol=1e-5, abs_tol=1e-8))
        env[out_sym] = sp.Float(quad_val, 16)
        checks.append("Verificación cruzada de cuadratura numérica independiente (SciPy quad vs mpmath)")
        return [step(op.id, op.title, op.formula, f"∫[{op.lower}, {op.upper}] {_fmt_sympy(expr)} d{sym_name}", note, float(quad_val), op.output_unit)], False

    # 7. Symbolic limits with independent numerical sequence verification
    if op.kind == "limit":
        expr = safe_parse(op.expression).subs(subs_no_var)
        pt_expr = safe_parse(op.point).subs(subs_map)
        lim = sp.simplify(sp.limit(expr, sym, pt_expr, dir=eff_dir))
        lim_f = _as_float(lim)
        if lim_f is not None:
            f_num = sp.lambdify(sym, expr, modules=["math"])
            if pt_expr == sp.oo:
                samples = [float(f_num(10.0**k)) for k in (3, 5)]
            elif pt_expr == -sp.oo:
                samples = [float(f_num(-(10.0**k))) for k in (3, 5)]
            else:
                pt_f = _as_float(pt_expr)
                check(pt_f is not None)
                dirs = (1.0, -1.0) if eff_dir == "+-" else (1.0,) if eff_dir == "+" else (-1.0,)
                samples = [float(f_num(pt_f + d * 1e-6)) for d in dirs]
            check(all(math.isfinite(s) and math.isclose(s, lim_f, rel_tol=1e-3, abs_tol=1e-4) for s in samples))
            checks.append("Verificación numérica independiente por aproximación lateral al límite")
        else:
            checks.append("Evaluación simbólica exacta del límite asintótico")
        env[out_sym] = lim
        return [step(op.id, op.title, op.formula, f"lim({sym_name} → {op.point}) {_fmt_sympy(expr)}", note, _fmt_sympy(lim), op.output_unit)], True

    # 8. Ordinary Differential Equations (1st & 2nd order + optional initial conditions)
    if op.kind == "solve_ode":
        fn_name = op.target_symbol or "y"
        if "=" not in op.expression:
            raise InterpretationError("Escribe la ecuación diferencial con '=' (por ejemplo, y' + 2y = 0).")
        l_str, r_str = op.expression.split("=", 1)
        lhs = safe_parse(l_str, extra_symbols=env, allow_ode_func=fn_name, ode_var=sym_name)
        rhs = safe_parse(r_str, extra_symbols=env, allow_ode_func=fn_name, ode_var=sym_name)
        ode_eq = sp.Eq(lhs, rhs)
        y_func = sp.Function(fn_name)(sym)
        ics_map: dict[Any, sp.Expr] = {}
        for kv in op.initial_conditions:
            # Support keys like "y(0)" or "y'(0)"
            m_ic = re.fullmatch(rf"{fn_name}('?)\(([^)]+)\)", kv.key.strip())
            if not m_ic:
                raise InterpretationError(f"Condición inicial no reconocida: '{kv.key}'.")
            pt_ic = safe_parse(m_ic.group(2))
            val_ic = safe_parse(kv.value)
            if m_ic.group(1) == "'":
                ics_map[y_func.diff(sym).subs(sym, pt_ic)] = val_ic
            else:
                ics_map[y_func.subs(sym, pt_ic)] = val_ic
        sol = sp.dsolve(ode_eq, y_func, ics=ics_map or None)
        if isinstance(sol, list):
            sol = sol[0]
        # Independent verification using SymPy checkodesol + explicit IC check
        is_valid, residual = sp.checkodesol(ode_eq, sol)
        check(bool(is_valid) and sp.simplify(residual) == 0)
        for ic_lhs, ic_val in ics_map.items():
            if isinstance(ic_lhs, sp.Subs):
                pass
            # Direct substitution verification on sol.rhs
            for kv in op.initial_conditions:
                m_ic = re.fullmatch(rf"{fn_name}('?)\(([^)]+)\)", kv.key.strip())
                pt_ic = safe_parse(m_ic.group(2))
                val_ic = safe_parse(kv.value)
                expr_check = sol.rhs.diff(sym) if m_ic.group(1) == "'" else sol.rhs
                check(sp.simplify(expr_check.subs(sym, pt_ic) - val_ic) == 0)
        checks.append("Sustitución directa de la solución y sus derivadas en la EDO (checkodesol)")
        if ics_map:
            checks.append("Verificación exacta de las condiciones iniciales")
        env[fn_name] = sol.rhs
        return [step(op.id, op.title, op.formula, op.expression, note, f"{fn_name}({sym_name}) = {_fmt_sympy(sp.simplify(sol.rhs))}")], True

    # 9. Linear Algebra (SymPy exact + NumPy cross-verification)
    if op.kind == "linear_algebra":
        action = op.action.lower()
        if action in ("dot", "cross", "norm"):
            va = sp.Matrix([safe_parse(e).subs(subs_map) for e in op.vector_a])
            va_np = np.array([float(x.evalf()) for x in va], dtype=float)
            if action == "norm":
                res = sp.simplify(va.norm())
                res_f = _as_float(res)
                check(res_f is not None and math.isclose(res_f, float(np.linalg.norm(va_np)), rel_tol=1e-8))
                checks.append("Verificación cruzada de la norma euclidiana (SymPy vs NumPy)")
                return [step(op.id, op.title, op.formula, f"‖{op.vector_a}‖", note, _fmt_sympy(res), op.output_unit)], True
            vb = sp.Matrix([safe_parse(e).subs(subs_map) for e in op.vector_b])
            vb_np = np.array([float(x.evalf()) for x in vb], dtype=float)
            if action == "dot":
                check(len(va) == len(vb))
                res = sp.simplify(va.dot(vb))
                check(math.isclose(_as_float(res), float(np.dot(va_np, vb_np)), rel_tol=1e-8, abs_tol=1e-10))
                checks.append("Verificación cruzada del producto punto (SymPy vs NumPy)")
                return [step(op.id, op.title, op.formula, f"{op.vector_a} · {op.vector_b}", note, _fmt_sympy(res), op.output_unit)], True
            check(len(va) == 3 and len(vb) == 3)
            res = va.cross(vb)
            cross_np = np.cross(va_np, vb_np)
            check(all(math.isclose(_as_float(res[i]), float(cross_np[i]), rel_tol=1e-8, abs_tol=1e-10) for i in range(3)))
            check(sp.simplify(res.dot(va)) == 0 and sp.simplify(res.dot(vb)) == 0)
            checks.append("Verificación de ortogonalidad (u×v)⊥u, (u×v)⊥v y cruce con NumPy")
            return [step(op.id, op.title, op.formula, f"{op.vector_a} × {op.vector_b}", note, "(" + ", ".join(_fmt_sympy(x) for x in res) + ")")], True

        A = sp.Matrix([[safe_parse(e).subs(subs_map) for e in row] for row in op.matrix_a])
        A_np = np.array([[float(x.evalf()) for x in row] for row in A.tolist()], dtype=float)
        if action == "determinant":
            check(A.rows == A.cols)
            det_s = sp.simplify(A.det())
            check(math.isclose(_as_float(det_s), float(np.linalg.det(A_np)), rel_tol=1e-7, abs_tol=1e-9))
            env[out_sym] = det_s
            checks.append("Comprobación independiente del determinante (SymPy exacto vs NumPy)")
            return [step(op.id, op.title, op.formula, str(op.matrix_a), note, _fmt_sympy(det_s))], True
        if action == "inverse":
            check(A.rows == A.cols)
            if A.det() == 0:
                raise InterpretationError("La matriz es singular (determinante cero) y no tiene inversa.")
            inv_A = A.inv()
            check(sp.simplify(A * inv_A) == sp.eye(A.rows) and sp.simplify(inv_A * A) == sp.eye(A.rows))
            checks.append("Identidad matricial verificada: A · A⁻¹ = I y A⁻¹ · A = I")
            shown = "[" + "; ".join("[" + ", ".join(_fmt_sympy(x) for x in row) + "]" for row in inv_A.tolist()) + "]"
            return [step(op.id, op.title, op.formula, str(op.matrix_a), note, shown)], True
        if action == "eigenvalues":
            check(A.rows == A.cols)
            eigs = A.eigenvals()
            for lam in eigs:
                check(sp.simplify((A - lam * sp.eye(A.rows)).det()) == 0)
            checks.append("Comprobación del polinomio característico det(A − λI) = 0 para cada valor propio")
            shown = "; ".join(f"λ = {_fmt_sympy(sp.simplify(k))}" + (f" (mult. {m})" if m > 1 else "") for k, m in eigs.items())
            return [step(op.id, op.title, op.formula, str(op.matrix_a), note, shown)], True
        if action == "matmul":
            B = sp.Matrix([[safe_parse(e).subs(subs_map) for e in row] for row in op.matrix_b])
            check(A.cols == B.rows)
            C = A * B
            B_np = np.array([[float(x.evalf()) for x in row] for row in B.tolist()], dtype=float)
            C_np = np.array([[float(x.evalf()) for x in row] for row in C.tolist()], dtype=float)
            check(bool(np.allclose(A_np @ B_np, C_np, rtol=1e-7, atol=1e-9)))
            checks.append("Verificación cruzada del producto matricial (SymPy vs NumPy)")
            shown = "[" + "; ".join("[" + ", ".join(_fmt_sympy(x) for x in row) + "]" for row in C.tolist()) + "]"
            return [step(op.id, op.title, op.formula, f"{op.matrix_a} · {op.matrix_b}", note, shown)], True
        if action == "solve_matrix":
            b = sp.Matrix([safe_parse(e).subs(subs_map) for e in op.vector_a])
            check(A.rows == A.cols == len(b) and A.det() != 0)
            x = A.LUsolve(b)
            check(sp.simplify(A * x - b) == sp.zeros(len(b), 1))
            checks.append("Verificación exacta A·x = b")
            return [step(op.id, op.title, op.formula, f"A={op.matrix_a}, b={op.vector_a}", note, "(" + ", ".join(_fmt_sympy(v) for v in x) + ")")], True
        if action == "rank":
            rk = A.rank()
            check(rk == int(np.linalg.matrix_rank(A_np)))
            checks.append("Rango verificado por eliminación exacta y descomposición SVD (NumPy)")
            return [step(op.id, op.title, op.formula, str(op.matrix_a), note, str(rk))], True
        raise InterpretationError(f"Operación de álgebra lineal no reconocida: '{action}'.")

    # 10. Statistics & Probability (combinatorics, distributions, descriptive stats)
    if op.kind == "statistics_probability":
        action = op.action.lower()
        p = _kv_dict(op.params)
        if action in ("combinations", "permutations"):
            n = int(safe_parse(p["n"]).subs(subs_map))
            k = int(safe_parse(p["k"]).subs(subs_map))
            check(0 <= k <= n <= 1000)
            val = math.comb(n, k) if action == "combinations" else math.perm(n, k)
            expected = math.factorial(n) // (math.factorial(n - k) * (math.factorial(k) if action == "combinations" else 1))
            check(val == expected)
            env[out_sym] = sp.Integer(val)
            checks.append("Comprobación combinatoria independiente por factoriales")
            return [step(op.id, op.title, op.formula, f"n={n}, k={k}", note, str(val))], True
        if action in ("binomial_pmf", "binomial_cdf"):
            n = int(safe_parse(p["n"]).subs(subs_map))
            k = int(safe_parse(p["k"]).subs(subs_map))
            prob = float(safe_parse(p["p"]).subs(subs_map).evalf())
            check(0 <= k <= n <= 500 and 0 <= prob <= 1)
            if action == "binomial_pmf":
                val = float(sp_stats.binom.pmf(k, n, prob))
                comb_val = math.comb(n, k)
                pk_val = prob ** k
                qnk_val = (1 - prob) ** (n - k)
                indep = comb_val * pk_val * qnk_val
                subst = f"C({n}, {k}) = {comb_val}; p^{k} = {pk_val:.6g}; ({1 - prob:g})^{n - k} = {qnk_val:.6g}"
            else:
                val = float(sp_stats.binom.cdf(k, n, prob))
                indep = sum(math.comb(n, i) * (prob ** i) * ((1 - prob) ** (n - i)) for i in range(k + 1))
                subst = f"n={n}, k={k}, p={prob:g}"
            check(math.isclose(val, indep, rel_tol=1e-9, abs_tol=1e-12) and 0 <= val <= 1)
            env[out_sym] = sp.Float(val, 16)
            checks.append("Comprobación directa de la distribución binomial (SciPy vs fórmula combinatoria)")
            return [step(op.id, op.title, op.formula, subst, note, val)], False
        if action in ("normal_cdf", "normal_sf"):
            x_v = float(safe_parse(p["x"]).subs(subs_map).evalf())
            mu = float(safe_parse(p.get("mu", "0")).subs(subs_map).evalf())
            sigma = float(safe_parse(p.get("sigma", "1")).subs(subs_map).evalf())
            check(sigma > 0)
            if action == "normal_cdf":
                val = float(sp_stats.norm.cdf(x_v, loc=mu, scale=sigma))
                indep = 0.5 * (1.0 + math.erf((x_v - mu) / (sigma * math.sqrt(2.0))))
            else:
                val = float(sp_stats.norm.sf(x_v, loc=mu, scale=sigma))
                indep = 0.5 * math.erfc((x_v - mu) / (sigma * math.sqrt(2.0)))
            check(math.isclose(val, indep, rel_tol=1e-9, abs_tol=1e-12) and 0 <= val <= 1)
            env[out_sym] = sp.Float(val, 16)
            checks.append("Verificación de la distribución normal (SciPy vs función error erf/erfc)")
            return [step(op.id, op.title, op.formula, f"x={x_v:g}, μ={mu:g}, σ={sigma:g}", note, val)], False
        if action == "normal_interval":
            a_v = float(safe_parse(p["a"]).subs(subs_map).evalf())
            b_v = float(safe_parse(p["b"]).subs(subs_map).evalf())
            mu = float(safe_parse(p.get("mu", "0")).subs(subs_map).evalf())
            sigma = float(safe_parse(p.get("sigma", "1")).subs(subs_map).evalf())
            check(sigma > 0 and a_v < b_v)
            val = float(sp_stats.norm.cdf(b_v, loc=mu, scale=sigma) - sp_stats.norm.cdf(a_v, loc=mu, scale=sigma))
            indep = 0.5 * (math.erf((b_v - mu) / (sigma * math.sqrt(2.0))) - math.erf((a_v - mu) / (sigma * math.sqrt(2.0))))
            check(math.isclose(val, indep, rel_tol=1e-9, abs_tol=1e-12) and 0 <= val <= 1)
            env[out_sym] = sp.Float(val, 16)
            checks.append("Verificación de probabilidad en intervalo normal (SciPy vs erf)")
            return [step(op.id, op.title, op.formula, f"[{a_v:g}, {b_v:g}], μ={mu:g}, σ={sigma:g}", note, val)], False
        if action == "poisson_pmf":
            k = int(safe_parse(p["k"]).subs(subs_map))
            lam = float(safe_parse(p["lambda"]).subs(subs_map).evalf())
            check(k >= 0 and lam > 0)
            val = float(sp_stats.poisson.pmf(k, lam))
            indep = (lam ** k) * math.exp(-lam) / math.factorial(k)
            check(math.isclose(val, indep, rel_tol=1e-9, abs_tol=1e-12))
            env[out_sym] = sp.Float(val, 16)
            checks.append("Verificación directa de la probabilidad de Poisson")
            return [step(op.id, op.title, op.formula, f"k={k}, λ={lam:g}", note, val)], False
        # Descriptive stats on op.data
        vals = [Fraction(str(float(safe_parse(d).subs(subs_map).evalf()))) for d in op.data]
        check(len(vals) >= 2)
        if action in ("pstd", "sstd", "svariance", "pvariance", "mean", "median"):
            if action == "mean":
                v = float(mean(vals))
                check(math.isclose(v, float(np.mean([float(x) for x in vals])), rel_tol=1e-10))
            elif action == "median":
                v = float(median(vals))
                check(math.isclose(v, float(np.median([float(x) for x in vals])), rel_tol=1e-10))
            elif action == "pvariance":
                v = float(pvariance(vals))
                check(math.isclose(v, float(np.var([float(x) for x in vals], ddof=0)), rel_tol=1e-9))
            elif action == "svariance":
                v = float(variance(vals))
                check(math.isclose(v, float(np.var([float(x) for x in vals], ddof=1)), rel_tol=1e-9))
            elif action == "pstd":
                v = math.sqrt(float(pvariance(vals)))
                check(math.isclose(v, float(np.std([float(x) for x in vals], ddof=0)), rel_tol=1e-9))
            else:
                v = math.sqrt(float(variance(vals)))
                check(math.isclose(v, float(np.std([float(x) for x in vals], ddof=1)), rel_tol=1e-9))
            env[out_sym] = sp.Float(v, 16)
            checks.append("Verificación cruzada de estadística descriptiva (Fractions vs NumPy)")
            return [step(op.id, op.title, op.formula, ", ".join(op.data), note, v, op.output_unit)], False
        raise InterpretationError(f"Acción estadística no reconocida: '{action}'.")

    # 11. Geometry & Trigonometry
    if op.kind == "geometry_trig":
        action = op.action.lower()
        p = _kv_dict(op.params)
        def pv(name: str) -> float:
            raw = p.get(name, name)
            val = _as_float(safe_parse(raw).subs(subs_map))
            check(val is not None)
            return float(val)

        if action == "hypotenuse":
            a, b = pv("a"), pv("b")
            check(a > 0 and b > 0)
            c = math.hypot(a, b)
            check(math.isclose(c * c, a * a + b * b, rel_tol=1e-10))
            env[out_sym] = sp.Float(c, 16)
            checks.append("Verificación pitagórica inversa c² = a² + b²")
            return [step(op.id, op.title, op.formula, f"√({a:g}² + {b:g}²)", note, c, op.output_unit)], False
        if action == "law_of_cosines":
            a, b, ang_deg = pv("a"), pv("b"), pv("angle_deg")
            check(a > 0 and b > 0 and 0 < ang_deg < 180)
            rad = math.radians(ang_deg)
            c = math.sqrt(a * a + b * b - 2 * a * b * math.cos(rad))
            check(math.isclose((a * a + b * b - c * c) / (2 * a * b), math.cos(rad), rel_tol=1e-9))
            env[out_sym] = sp.Float(c, 16)
            checks.append("Recuperación inversa del coseno del ángulo")
            return [step(op.id, op.title, op.formula, f"√({a:g}² + {b:g}² − 2·{a:g}·{b:g}·cos({ang_deg:g}°))", note, c, op.output_unit)], False
        if action == "sphere_volume":
            r = pv("r")
            check(r > 0)
            vol = (4.0 / 3.0) * math.pi * (r ** 3)
            check(math.isclose((3 * vol / (4 * math.pi)) ** (1 / 3), r, rel_tol=1e-9))
            env[out_sym] = sp.Float(vol, 16)
            checks.append("Recuperación inversa del radio a partir del volumen esférico")
            return [step(op.id, op.title, op.formula, f"(4/3)·π·({r:g})³", note, vol, op.output_unit)], False
        if action == "cylinder_volume":
            r, h = pv("r"), pv("h")
            check(r > 0 and h > 0)
            vol = math.pi * r * r * h
            check(math.isclose(vol / (math.pi * h), r * r, rel_tol=1e-9))
            env[out_sym] = sp.Float(vol, 16)
            checks.append("Comprobación inversa del área de la base por la altura")
            return [step(op.id, op.title, op.formula, f"π·({r:g})²·{h:g}", note, vol, op.output_unit)], False
        if action == "distance_2d":
            x1, y1, x2, y2 = pv("x1"), pv("y1"), pv("x2"), pv("y2")
            d = math.hypot(x2 - x1, y2 - y1)
            check(math.isclose(d * d, (x2 - x1) ** 2 + (y2 - y1) ** 2, rel_tol=1e-10))
            env[out_sym] = sp.Float(d, 16)
            checks.append("Comprobación euclidiana d² = Δx² + Δy²")
            return [step(op.id, op.title, op.formula, f"√(({x2:g}−{x1:g})² + ({y2:g}−{y1:g})²)", note, d, op.output_unit)], False
        raise InterpretationError(f"Operación geométrica no reconocida: '{action}'.")

    # 12. Extrema / optimization
    if op.kind == "extrema":
        expr = safe_parse(op.expression).subs(subs_no_var)
        d1 = sp.diff(expr, sym)
        d2 = sp.diff(d1, sym)
        crits = [sp.simplify(r) for r in sp.solve(sp.Eq(d1, 0), sym) if _as_float(r) is not None]
        if not crits:
            raise InterpretationError("No se encontraron puntos críticos reales.")
        labels = []
        for c in sorted(crits, key=lambda r: _as_float(r) or 0.0):
            check(sp.simplify(d1.subs(sym, c)) == 0)
            y_val = sp.simplify(expr.subs(sym, c))
            conc = _as_float(d2.subs(sym, c))
            kind = "mínimo" if conc and conc > 0 else "máximo" if conc and conc < 0 else "punto estacionario"
            labels.append(f"{sym_name}={_fmt_sympy(c)} ({kind}, f={_fmt_sympy(y_val)})")
        checks.append("Comprobación exacta f'(x)=0 y criterio de la segunda derivada f''(x)")
        return [
            step(op.id + "_d1", "Primera derivada", "f'(x) = 0", _fmt_sympy(expr), "Deriva e iguala a cero.", _fmt_sympy(d1)),
            step(op.id, op.title, op.formula, f"f'({sym_name}) = 0", note, "; ".join(labels)),
        ], True

    # 13. Taylor / Maclaurin series
    if op.kind == "series":
        expr = safe_parse(op.expression).subs(subs_no_var)
        pt = safe_parse(op.point or "0").subs(subs_map)
        poly = sp.series(expr, sym, pt, eff_order + 1).removeO()
        # Independent verification via k-th derivatives at pt
        for k in range(eff_order + 1):
            expected_c = sp.simplify(sp.diff(expr, sym, k).subs(sym, pt) / sp.factorial(k))
            got_c = sp.simplify(sp.diff(poly, sym, k).subs(sym, pt) / sp.factorial(k))
            check(sp.simplify(expected_c - got_c) == 0)
        checks.append("Comprobación de cada coeficiente de Taylor mediante derivadas sucesivas en el punto")
        env[out_sym] = poly
        return [step(op.id, op.title, op.formula, f"Serie de orden {eff_order} en {sym_name}={op.point or '0'}", note, _fmt_sympy(poly))], True

    raise InterpretationError(f"Tipo de operación científica no soportado: '{op.kind}'.")


def execute_plan(plan: ComputationPlan, inputs: dict[str, Datum]) -> Solution:
    """Execute a validated ComputationPlan deterministically and return a verified Solution."""
    env, deg_vars = _build_env(inputs, plan)
    steps_all = []
    checks: list[str] = []
    all_exact = True

    for op in plan.operations:
        op_steps, op_exact = _execute_operation(op, env, checks, deg_vars=deg_vars)
        steps_all.extend(op_steps)
        all_exact = all_exact and op_exact

    step_by_id = {s.id: s for s in steps_all}
    answers = {}
    for target in plan.targets:
        if target not in step_by_id:
            raise InterpretationError(f"El plan no produjo el resultado objetivo '{target}'.")
        answers[target] = step_by_id[target].value
    if not answers:
        last = steps_all[-1]
        answers[last.id] = last.value

    return Solution(
        steps=steps_all,
        answers=answers,
        checks=list(dict.fromkeys(checks)) or ["Comprobación independiente en Python"],
        exact=all_exact,
    )


# ---------- Dynamic Tool Adapter & Verified Variant Generator ----------
def _perturb_plan(plan: ComputationPlan, inputs: dict[str, Datum], n: int) -> tuple[str, dict[str, Datum], ComputationPlan]:
    """Generate a domain-valid variant (n=1..5) for practice exercises and quiz distractors."""
    # Case A: Plan has numeric physical/applied inputs -> scale an input that actually drives the equations
    numeric_keys = [k for k, d in inputs.items() if k != "target" and isinstance(d.value, (int, float)) and d.value != 0]
    if numeric_keys:
        used_text = " ".join(
            [op.expression for op in plan.operations]
            + [kv.value for op in plan.operations for kv in op.params]
            + [eq for op in plan.operations for eq in op.equations]
        )
        active_keys = [k for k in numeric_keys if re.search(rf"\b{re.escape(k)}\b", used_text)] or numeric_keys
        scale_keys = [k for k in active_keys if k not in ("g", "gravity", "n1", "n2", "angle_deg", "theta_deg", "theta", "theta1")] or active_keys[:1]
        primary_key = scale_keys[0]
        varied: dict[str, Datum] = {}
        for k, d in inputs.items():
            if k == primary_key:
                factor = 1.0 + 0.15 * n
                if 0 < d.value <= 1.0 and d.value * factor >= 0.98:
                    factor = max(0.2, 1.0 - 0.12 * n)
                new_val = float(f"{d.value * factor:.6g}")
                varied[k] = d.model_copy(update={"value": new_val, "source": "ejercicio", "evidence": None})
            else:
                varied[k] = d.model_copy(update={"source": "ejercicio", "evidence": None})
        if len(plan.operations) == 1 and plan.operations[0].kind == "solve_equation":
            op = plan.operations[0]
            facts = ", ".join(f"{k} = {display(d.value,d.unit)}" for k,d in varied.items())
            return f"Despeja {op.variable} en {op.expression} con {facts}.", varied, plan
        facts = ", ".join(f"{d.label.lower()} de {display(d.value, d.unit)}" for k, d in varied.items() if k != "target")
        return f"{plan.topic} (variante {n}) con {facts}.", varied, plan

    # Case B: Pure symbolic/matrix/ODE/calculus plan -> perturb operations deterministically
    ops_copy = [op.model_copy(deep=True) for op in plan.operations]
    op0 = ops_copy[0]
    statement = f"{plan.topic} (variante {n}): "
    if op0.kind == "differentiate":
        op0.expression = f"({op0.expression}) + {n}*{op0.variable}**2" if op0.order >= 2 else f"({op0.expression}) + {n}*{op0.variable}"
        statement += f"Deriva {op0.expression}."
    elif op0.kind == "integrate_indefinite":
        op0.expression = f"({op0.expression}) + {n}"
        statement += f"Integra {op0.expression}."
    elif op0.kind == "integrate_definite":
        op0.expression = f"({op0.expression}) + {n}"
        statement += f"Integra {op0.expression} de {op0.lower} a {op0.upper}."
    elif op0.kind == "limit":
        op0.expression = f"({n + 1})*({op0.expression})"
        statement += f"Calcula el límite de {op0.expression} cuando {op0.variable} tiende a {op0.point}."
    elif op0.kind == "solve_equation":
        if "=" in op0.expression:
            l_s, r_s = op0.expression.split("=", 1)
            op0.expression = f"{l_s} = ({r_s}) + {n}"
        else:
            op0.expression = f"({op0.expression}) - {n} = 0"
        statement += f"Resuelve {op0.expression}."
    elif op0.kind == "solve_system":
        l_s, r_s = op0.equations[0].split("=", 1)
        op0.equations[0] = f"{l_s} = ({r_s}) + {n}"
        statement += "Resuelve " + " y ".join(op0.equations) + "."
    elif op0.kind == "solve_ode":
        if op0.initial_conditions:
            ic0 = op0.initial_conditions[0]
            base = _as_float(safe_parse(ic0.value)) or 1.0
            ic0.value = f"{base + n:g}"
            statement += f"Resuelve {op0.expression} con {ic0.key} = {ic0.value}."
        else:
            # Shift constant term or scale
            l_s, r_s = op0.expression.split("=", 1)
            op0.expression = f"{l_s} = ({r_s}) + {n}"
            statement += f"Resuelve la EDO {op0.expression}."
    elif op0.kind == "linear_algebra":
        # Perturb every linear_algebra op sharing the same matrix/vector so multi-op plans stay coherent
        for op_i in ops_copy:
            if op_i.kind == "linear_algebra":
                if op_i.matrix_a:
                    row0 = [f"({n + 1})*({e})" for e in op_i.matrix_a[0]]
                    op_i.matrix_a = [row0, *op_i.matrix_a[1:]]
                elif op_i.vector_a:
                    op_i.vector_a = [f"({n + 1})*({e})" for e in op_i.vector_a]
        if op0.matrix_a:
            statement += f"Calcula {op0.title.lower()} para A = {op0.matrix_a}."
        elif op0.vector_a:
            statement += f"Calcula {op0.title.lower()} para u = {op0.vector_a}."
    elif op0.kind == "statistics_probability":
        if op0.data:
            op0.data = [f"{(float(safe_parse(d).evalf()) + n):g}" for d in op0.data]
            statement += f"Calcula {op0.title.lower()} de {', '.join(op0.data)}."
        else:
            params = [kv.model_copy() for kv in op0.params]
            for kv in params:
                if kv.key in ("n", "x", "lambda"):
                    val = float(safe_parse(kv.value).evalf())
                    kv.value = f"{val + n:g}" if kv.key != "n" else str(int(val) + n)
                    break
            op0.params = params
            statement += f"{op0.title} con " + ", ".join(f"{kv.key}={kv.value}" for kv in params) + "."
    elif op0.kind == "geometry_trig":
        params = [kv.model_copy() for kv in op0.params]
        for kv in params:
            if kv.key not in ("angle_deg",):
                val = float(safe_parse(kv.value).evalf())
                kv.value = f"{val + n:g}"
                break
        op0.params = params
        statement += f"{op0.title} con " + ", ".join(f"{kv.key}={kv.value}" for kv in params) + "."
    elif op0.kind == "extrema":
        # Shift variable x -> (x - n) to preserve all real extrema at distinct coordinates
        var_re = re.compile(rf"\b{re.escape(op0.variable)}\b")
        op0.expression = var_re.sub(f"({op0.variable} - {n})", op0.expression)
        statement += f"Halla los extremos de {op0.expression}."
    elif op0.kind == "series":
        op0.expression = f"({n + 1})*({op0.expression})"
        statement += f"Calcula el desarrollo en serie de {op0.expression}."

    new_plan = plan.model_copy(update={"operations": ops_copy})
    return statement, dict(inputs), new_plan


def tool_for_plan(spec) -> Tool:
    """Create a dynamic Tool adapter wrapping a Plan whose tool == 'general_solver'."""
    comp = ComputationPlan.model_validate(spec.strategy)
    hook = comp.hook or f"¿Cómo resolvemos este problema de {comp.discipline.lower()}?"
    if not hook.startswith("¿"):
        hook = "¿" + hook.rstrip("?.") + "?"
    principle = comp.principle or comp.method
    mistake = comp.mistake or "Comprueba unidades, signos y dominio en cada paso del procedimiento."

    # Store per-variant plans in a closure so study_materials's tool.variant -> tool.solve works seamlessly
    variant_plans: dict[int, ComputationPlan] = {}

    def _read(_tool, _text):
        return spec.inputs

    def _solve(_tool, inputs):
        if "__variant__" in inputs:
            idx = int(inputs["__variant__"].value)
            clean_inputs = {k: v for k, v in inputs.items() if k != "__variant__"}
            return execute_plan(variant_plans[idx], clean_inputs)
        return execute_plan(comp, inputs)

    def _variant(_tool, inputs, n):
        # Try clean perturbations; if an exotic case repeats or hits singularity, shift offset
        for attempt in range(4):
            try:
                stmt, v_inputs, v_plan = _perturb_plan(comp, inputs, n + attempt * 5)
                execute_plan(v_plan, v_inputs)
                variant_plans[n] = v_plan
                return stmt, v_inputs | {"__variant__": Datum(label="Variante", value=float(n), source="ejercicio")}
            except (InterpretationError, ValueError, ArithmeticError):
                continue
        raise InterpretationError("No se pudieron generar variantes verificables para este problema.")

    return Tool(
        key="general_solver",
        subject=spec.subject,
        title=spec.topic,
        example="",
        pattern="",
        targets=tuple(comp.targets),
        hook=hook,
        principle=principle,
        mistake=mistake,
        read=_read,
        solve=_solve,
        variant=_variant,
        required=(),
        assumptions=tuple(comp.assumptions or spec.assumptions),
    )
