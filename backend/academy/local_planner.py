"""Generalist local problem planner mapping diverse math & physics problems to ComputationPlans."""
from __future__ import annotations

import math
import re
from typing import Any

from backend.services.openrouter import InterpretationError
from .contracts import Datum, Plan
from .scientific import ComputationPlan, KeyValue, OperationSpec, safe_parse
from .units import CONSTANTS, convert_to_si, parse_number_literal


_NUM = r"[+\-−]?\d+(?:[.,]\d+)?(?:\s*[×x·*]\s*10\s*(?:\^|\*\*)\s*[+\-−]?\d+|[eE][+\-−]?\d+)?"


def _find_all_measurements(text: str, unit_pattern: str, *, temperature_delta: bool = False) -> list[tuple[float, str, float, str, str]]:
    """Find all `(raw_val, raw_unit, si_val, si_unit, evidence)` matching `unit_pattern`."""
    pat = re.compile(
        rf"(?<![\w.,+\-−])({_NUM})\s*({unit_pattern})(?![a-zA-Záéíóúüñ²³^/])",
        re.I,
    )
    hits = []
    for m in pat.finditer(text):
        raw_val = parse_number_literal(m.group(1))
        raw_unit = m.group(2).strip()
        si_val, si_unit, _ = convert_to_si(raw_val, raw_unit, temperature_delta=temperature_delta)
        hits.append((raw_val, raw_unit, si_val, si_unit, m.group(0)))
    return hits


def _first_meas(text: str, unit_pattern: str, *, temperature_delta: bool = False):
    hits = _find_all_measurements(text, unit_pattern, temperature_delta=temperature_delta)
    return hits[0] if hits else None


def _datum(label: str, si_val: float, si_unit: str, evidence: str) -> Datum:
    return Datum(label=label, value=float(si_val), unit=si_unit, source="enunciado", evidence=evidence)


def _make_plan(
    *,
    subject: str,
    level: str,
    comp: ComputationPlan,
    inputs: dict[str, Datum],
    missing: list[dict[str, str]] | None = None,
) -> Plan:
    return Plan(
        subject=subject,
        tool="general_solver",
        topic=comp.topic,
        method=comp.method,
        discipline=comp.discipline,
        level=level,
        interpreter="local",
        interpreter_model=None,
        inputs=inputs,
        unknowns=list(comp.targets),
        assumptions=list(comp.assumptions),
        strategy=comp.model_dump(),
        missing=missing or [],
    )


def _strip_leading_verbs(text: str, extra_words: str = "") -> str:
    s = text.strip().strip("¿?").rstrip(". ")
    s = re.sub(
        r"^(?:por favor,?\s+)?(?:calcula|calcular|halla|hallar|encuentra|encontrar|determina|determinar|"
        r"obtén|obtener|resuelve|resolver|evalúa|evaluar|deriva|derivar|integra|integrar|simplifica)\b[\s:]*",
        "", s, flags=re.I,
    )
    if extra_words:
        s = re.sub(rf"^(?:la |el |los |las |un |una )?(?:{extra_words})\b(?:\s+de)?[\s:]*", "", s, flags=re.I)
    return s.strip()


def _parse_matrices(text: str) -> list[list[list[str]]]:
    """Extract nested bracket matrices like [[2, 1], [5, 3]] from text."""
    matrices = []
    for m in re.finditer(r"\[\s*(?:\[[^\[\]]+\]\s*(?:,|;)?\s*)+\]", text):
        rows = []
        for rm in re.finditer(r"\[([^\[\]]+)\]", m.group(0)):
            cells = [c.strip() for c in re.split(r"[,;\s]+", rm.group(1).strip()) if c.strip()]
            if cells:
                rows.append(cells)
        if rows and len({len(r) for r in rows}) == 1:
            matrices.append(rows)
    return matrices


def _parse_vectors(text: str) -> list[list[str]]:
    """Extract flat vectors like [1, 2, 3] or (1, 2, 3) when not nested matrices."""
    vecs = []
    for m in re.finditer(r"(?<!\[)\[\s*([^[\]]+?)\s*\](?!\])", text):
        cells = [c.strip() for c in re.split(r"[,;]+", m.group(1).strip()) if c.strip()]
        if len(cells) >= 2:
            vecs.append(cells)
    return vecs


# ---------- Branch Planners ----------
def _plan_ode(text: str, level: str) -> Plan | None:
    if not re.search(r"ecuación diferencial|\bEDO\b|\bODE\b|y''|y'", text, re.I):
        return None
    # Extract initial conditions like y(0) = 3, y'(0) = 0
    ics: list[KeyValue] = []
    for m in re.finditer(r"\b(y'?\(\s*[^)]+\s*\))\s*=\s*([+\-−0-9./pi ]+?)(?=\s*(?:,|;|y\b|\.$|$))", text, re.I):
        ics.append(KeyValue(key=m.group(1).replace(" ", ""), value=m.group(2).strip()))
    # Remove IC clauses and leading Spanish preamble before matching the ODE itself
    clean = re.sub(r"\b(?:con|sujeta a|donde)\b.*$", "", text, flags=re.I).strip().rstrip(".")
    clean = _strip_leading_verbs(clean, r"ecuación\s+diferencial(?:\s+ordinaria)?|edo|ode")
    eq_m = re.search(r"([a-zA-Z0-9'()+*/^·×−\s-]+=[a-zA-Z0-9'()+*/^·×−\s-]+)", clean)
    if not eq_m or "'" not in eq_m.group(1):
        return None
    ode_str = eq_m.group(1).strip()
    comp = ComputationPlan(
        discipline="Ecuaciones diferenciales",
        topic="Ecuación diferencial ordinaria",
        method="Resolución simbólica de EDO con comprobación directa por derivación (checkodesol).",
        operations=[OperationSpec(
            kind="solve_ode", id="answer", title="Solución de la EDO",
            formula=ode_str, expression=ode_str, variable="x", target_symbol="y",
            initial_conditions=ics,
            explanation="Integra la ecuación diferencial y aplica las condiciones iniciales cuando existen.",
        )],
        targets=["answer"],
        hook="¿Qué función satisface esta ecuación diferencial?",
        principle="Una ecuación diferencial relaciona una función con sus derivadas; resolverla encuentra la función o familia de funciones que la cumplen.",
        mistake="No olvides aplicar las condiciones iniciales para determinar las constantes de integración.",
        assumptions=["La función buscada y(x) es derivable en su dominio real."],
    )
    return _make_plan(subject="math", level=level, comp=comp, inputs={"ode": Datum(label="EDO", value=ode_str, evidence=ode_str)})


def _plan_limit(text: str, level: str) -> Plan | None:
    m = re.search(
        r"\bl[ií]mite\b(?:\s+de)?\s+(.+?)\s+(?:cuando|con|si)\s+([a-zA-Z])\s*(?:tiende\s+a|→|->)\s*([+\-−]?(?:infinito|oo|∞|[\w./π*+-]+))",
        text, re.I,
    )
    if not m:
        return None
    expr_raw = m.group(1).strip().strip("() ") if m.group(1).strip().startswith("(") and m.group(1).strip().endswith(")") and m.group(1).count("(") == 1 else m.group(1).strip()
    var = m.group(2)
    pt = m.group(3).strip().rstrip(".?").replace("infinito", "oo").replace("∞", "oo")
    direction = "+-"
    if re.search(r"por\s+la\s+derecha|\+$", pt, re.I):
        direction = "+"
        pt = re.sub(r"\s*por\s+la\s+derecha|\+$", "", pt, flags=re.I).strip()
    elif re.search(r"por\s+la\s+izquierda|-$", pt, re.I) and not re.fullmatch(r"-\d.*", pt):
        direction = "-"
        pt = re.sub(r"\s*por\s+la\s+izquierda|-$", "", pt, flags=re.I).strip()
    safe_parse(expr_raw)
    comp = ComputationPlan(
        discipline="Cálculo diferencial",
        topic="Cálculo de límites",
        method="Evaluación simbólica del límite verificada mediante aproximación numérica lateral.",
        operations=[OperationSpec(
            kind="limit", id="answer", title="Valor del límite",
            formula=f"lim({var} → {pt}) {expr_raw}", expression=expr_raw,
            variable=var, point=pt, direction=direction,
            explanation="Analiza el comportamiento de la función al acercarse al punto límite.",
        )],
        targets=["answer"],
        hook="¿Hacia qué valor se aproxima esta función en el límite?",
        principle="El límite describe a qué valor se acerca f(x) cuando x se aproxima a un punto, aunque la expresión no esté definida exactamente ahí.",
        mistake="No sustituyas mecánicamente cuando aparece una indeterminación 0/0 o ∞/∞; simplifica o analiza el comportamiento límite.",
        assumptions=["Evaluación en los números reales."],
    )
    return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Expresión", value=expr_raw, evidence=expr_raw)})


def _plan_series_or_extrema(text: str, level: str) -> Plan | None:
    if re.search(r"\bserie\s+de\s+(?:taylor|maclaurin)\b", text, re.I):
        m = re.search(r"serie\s+de\s+(?:taylor|maclaurin)\s+de\s+(.+?)(?:\s+de\s+orden\s+(\d+))?(?:\s+(?:en|alrededor\s+de)\s+x\s*=\s*([+\-−\d./pi]+))?[.?!]?$", text, re.I)
        if not m:
            return None
        expr_raw = m.group(1).strip()
        order = min(4, max(1, int(m.group(2) or 4)))
        pt = (m.group(3) or "0").strip()
        safe_parse(expr_raw)
        comp = ComputationPlan(
            discipline="Cálculo y series",
            topic="Desarrollo en serie de Taylor",
            method="Aproximación polinómica de Taylor verificada mediante derivadas sucesivas.",
            operations=[OperationSpec(
                kind="series", id="answer", title="Polinomio de Taylor",
                formula=f"∑ f^(k)({pt})/k! · (x − {pt})^k", expression=expr_raw,
                variable="x", point=pt, order=order,
                explanation="Evalúa las derivadas sucesivas en el punto de expansión para construir el polinomio.",
            )],
            targets=["answer"],
            hook="¿Cómo aproximamos esta función mediante un polinomio?",
            principle="La serie de Taylor aproxima una función suave alrededor de un punto usando sus derivadas sucesivas.",
            mistake="No omitas el factorial k! en el denominador de cada término.",
            assumptions=["Función infinitamente derivable en el punto de expansión."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Función", value=expr_raw, evidence=expr_raw)})

    if re.search(r"\b(?:máximos?\s+y\s+mínimos?|puntos?\s+críticos?|extremos?\s+(?:locales?|relativos?))\b", text, re.I):
        m = re.search(r"(?:máximos?\s+y\s+mínimos?|puntos?\s+críticos?|extremos?(?:\s+(?:locales?|relativos?))?)\s+(?:de\s+)?(?:f\(x\)\s*=\s*)?(.+?)[.?!]?$", text, re.I)
        if not m:
            return None
        expr_raw = m.group(1).strip()
        safe_parse(expr_raw)
        comp = ComputationPlan(
            discipline="Cálculo diferencial",
            topic="Extremos y puntos críticos",
            method="Cálculo de puntos críticos con f'(x)=0 y clasificación por segunda derivada.",
            operations=[OperationSpec(
                kind="extrema", id="answer", title="Puntos críticos y extremos",
                formula="f'(x) = 0, signo de f''(x)", expression=expr_raw, variable="x",
                explanation="Resuelve f'(x) = 0 y usa el signo de f''(x) para distinguir mínimos y máximos.",
            )],
            targets=["answer"],
            hook="¿Dónde alcanza esta función sus máximos y mínimos?",
            principle="Los extremos locales de una función derivable ocurren donde la derivada se anula y la concavidad determina si es máximo o mínimo.",
            mistake="Comprueba siempre la segunda derivada: f'(x)=0 por sí sola no garantiza si el punto es máximo o mínimo.",
            assumptions=["Función dos veces derivable en los reales."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Función", value=expr_raw, evidence=expr_raw)})
    return None


def _plan_calculus(text: str, level: str) -> Plan | None:
    # Definite integral with general functions (trig, exp, log, pi, etc.)
    m_def = re.search(
        r"(?:integra(?:l)?(?:\s+definida)?(?:\s+de)?|∫)\s+(.+?)\s+(?:d[xX]\s+)?(?:entre|desde|de)\s+([+\-−\w./π*]+)\s+(?:y|hasta|a)\s+([+\-−\w./π*]+)",
        text, re.I,
    )
    if m_def:
        expr_raw = re.sub(r"\s+dx$", "", m_def.group(1).strip(), flags=re.I)
        lo, hi = m_def.group(2).strip().rstrip("."), m_def.group(3).strip().rstrip(".")
        safe_parse(expr_raw)
        safe_parse(lo)
        safe_parse(hi)
        comp = ComputationPlan(
            discipline="Cálculo integral",
            topic="Integral definida",
            method="Integración simbólica con SymPy y verificación cruzada con cuadratura numérica SciPy.",
            operations=[OperationSpec(
                kind="integrate_definite", id="answer", title="Integral definida",
                formula="∫[a,b] f(x) dx = F(b) − F(a)", expression=expr_raw,
                variable="x", lower=lo, upper=hi,
                explanation="Halla el valor acumulado en el intervalo y contrasta con cuadratura numérica.",
            )],
            targets=["answer"],
            hook="¿Cuánto acumula esta función entre los dos límites?",
            principle="La integral definida mide la acumulación neta de f(x) en el intervalo dado.",
            mistake="Respeta el orden de los límites y comprueba que la función sea integrable en todo el intervalo.",
            assumptions=["Función integrable en el intervalo real indicado."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Integrando", value=expr_raw, evidence=expr_raw)})

    # General derivative (including higher order or point evaluation)
    if re.search(r"\b(?:deriv(?:a|ada|ar))\b", text, re.I):
        order = 2 if re.search(r"\bsegunda\s+derivada\b", text, re.I) else 3 if re.search(r"\btercera\s+derivada\b", text, re.I) else 1
        point = ""
        cleaned = text
        m_pt = re.search(r"\s+(?:en|evaluada\s+en)\s+x\s*=\s*([+\-−\d./pi]+)\b.*$", cleaned, re.I)
        if m_pt:
            point = m_pt.group(1).strip()
            cleaned = cleaned[:m_pt.start()]
        expr_raw = _strip_leading_verbs(cleaned, r"(?:primera |segunda |tercera )?derivada")
        expr_raw = re.sub(r"^(?:f\(x\)\s*=\s*|y\s*=\s*)", "", expr_raw, flags=re.I).strip()
        if not expr_raw:
            return None
        safe_parse(expr_raw)
        comp = ComputationPlan(
            discipline="Cálculo diferencial",
            topic=f"Derivada de orden {order}" if order > 1 else "Derivada simbólica",
            method="Derivación simbólica con SymPy verificada numéricamente por diferencias finitas.",
            operations=[OperationSpec(
                kind="differentiate", id="answer",
                title=f"Derivada en x = {point}" if point else f"Derivada{' de orden ' + str(order) if order > 1 else ''}",
                formula=f"d^{order}f/dx^{order}" if order > 1 else "df/dx",
                expression=expr_raw, variable="x", order=order, point=point,
                explanation="Aplica reglas de derivación (producto, cociente, cadena) y verifica numéricamente.",
            )],
            targets=["answer"],
            hook="¿Cómo cambia la razón de cambio instantánea de esta función?",
            principle="La derivada mide la tasa instantánea de cambio aplicando reglas de potencia, producto, cociente y cadena.",
            mistake="No olvides multiplicar por la derivada de la función interna al aplicar la regla de la cadena.",
            assumptions=["Función derivable en el dominio real de la variable x."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Función", value=expr_raw, evidence=expr_raw)})

    # General indefinite integral
    if re.search(r"\b(?:integra(?:r|l)?(?:\s+indefinida)?|primitiva|antiderivada)\b|∫", text, re.I):
        expr_raw = _strip_leading_verbs(text, r"integral(?:\s+indefinida)?|primitiva|antiderivada")
        expr_raw = re.sub(r"^∫\s*", "", expr_raw)
        expr_raw = re.sub(r"\s*dx$", "", expr_raw, flags=re.I).strip()
        if not expr_raw:
            return None
        safe_parse(expr_raw)
        comp = ComputationPlan(
            discipline="Cálculo integral",
            topic="Integral indefinida",
            method="Integración simbólica verificada al derivar la primitiva obtenida.",
            operations=[OperationSpec(
                kind="integrate_indefinite", id="answer", title="Familia de primitivas",
                formula="∫ f(x) dx = F(x) + C", expression=expr_raw, variable="x",
                explanation="Determina la antiderivada elemental y comprueba que su derivada recupera f(x).",
            )],
            targets=["answer"],
            hook="¿Qué función al derivarse produce este integrando?",
            principle="La integral indefinida recupera la familia de primitivas cuya derivada coincide con la función dada.",
            mistake="Agrega siempre la constante de integración + C y deriva el resultado para comprobarlo.",
            assumptions=["Integración indefinida sobre un intervalo real continuo."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"expression": Datum(label="Integrando", value=expr_raw, evidence=expr_raw)})
    return None


def _plan_linear_algebra(text: str, level: str) -> Plan | None:
    mats = _parse_matrices(text)
    if mats:
        action = (
            "determinant" if re.search(r"\bdeterminante\b", text, re.I) else
            "inverse" if re.search(r"\binversa\b", text, re.I) else
            "eigenvalues" if re.search(r"\b(?:valores?\s+propios?|eigenvalores?|autovalores?)\b", text, re.I) else
            "rank" if re.search(r"\brango\b", text, re.I) else
            "matmul" if len(mats) >= 2 and re.search(r"\b(?:multiplica|producto)\b", text, re.I) else
            ""
        )
        if not action:
            return None
        titles = {
            "determinant": ("Determinante de matriz", "det(A)"),
            "inverse": ("Matriz inversa", "A⁻¹ tal que A·A⁻¹ = I"),
            "eigenvalues": ("Valores propios", "det(A − λI) = 0"),
            "rank": ("Rango de la matriz", "rank(A)"),
            "matmul": ("Producto matricial", "C = A · B"),
        }
        title, formula = titles[action]
        comp = ComputationPlan(
            discipline="Álgebra lineal",
            topic=title,
            method="Cálculo matricial exacto en SymPy con verificación independiente en NumPy.",
            operations=[OperationSpec(
                kind="linear_algebra", id="answer", title=title, formula=formula,
                action=action, matrix_a=mats[0], matrix_b=mats[1] if len(mats) > 1 else [],
                explanation="Ejecuta la operación matricial y verifica la identidad algebraica correspondiente.",
            )],
            targets=["answer"],
            hook="¿Qué propiedades revela esta transformación matricial?",
            principle="El álgebra lineal opera sobre matrices respetando las reglas de filas, columnas e invariantes como el determinante.",
            mistake="Verifica las dimensiones de las matrices y que el determinante no sea cero antes de invertir.",
            assumptions=["Matriz de entradas reales."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"matrix": Datum(label="Matriz A", value=str(mats[0]), evidence=str(mats[0]))})

    vecs = _parse_vectors(text)
    if vecs:
        action = (
            "dot" if re.search(r"\bproducto\s+(?:punto|escalar)\b", text, re.I) else
            "cross" if re.search(r"\bproducto\s+(?:cruz|vectorial)\b", text, re.I) else
            "norm" if re.search(r"\b(?:norma|módulo|magnitud)\b", text, re.I) else
            ""
        )
        if action and (action == "norm" or len(vecs) >= 2):
            titles = {
                "dot": ("Producto punto", "u · v = ∑ uᵢvᵢ"),
                "cross": ("Producto vectorial", "u × v"),
                "norm": ("Norma euclidiana", "‖u‖ = √(∑ uᵢ²)"),
            }
            title, formula = titles[action]
            comp = ComputationPlan(
                discipline="Álgebra lineal",
                topic=title,
                method="Operación vectorial exacta en SymPy verificada con NumPy.",
                operations=[OperationSpec(
                    kind="linear_algebra", id="answer", title=title, formula=formula,
                    action=action, vector_a=vecs[0], vector_b=vecs[1] if len(vecs) > 1 else [],
                    explanation="Opera componente a componente y verifica el resultado.",
                )],
                targets=["answer"],
                hook="¿Cómo se combinan geométricamente estos vectores?",
                principle="Las operaciones vectoriales conectan coordenadas algebraicas con longitudes, ángulos y ortogonalidad.",
                mistake="Asegúrate de que ambos vectores tengan la misma dimensión (y dimensión tres para el producto cruz).",
                assumptions=["Vectores en el espacio euclidiano real."],
            )
            return _make_plan(subject="math", level=level, comp=comp, inputs={"vector": Datum(label="Vector u", value=str(vecs[0]), evidence=str(vecs[0]))})
    return None


def _plan_system_or_equation(text: str, level: str) -> Plan | None:
    # System of equations: two or more '=' signs
    if text.count("=") >= 2 and re.search(r"\b(?:sistema|resuelve|ecuaciones)\b", text, re.I):
        clean_sys = _strip_leading_verbs(text, r"sistema(?:\s+de\s+ecuaciones(?:\s+lineales)?)?|ecuaciones")
        parts = [
            p.strip().rstrip(".,;")
            for p in re.split(r"(?<![+\-−*/=(])\s+y\s+(?![=+\-−*/)])|,|;", clean_sys)
            if "=" in p
        ]
        split_eqs = []
        for part in parts:
            cleaned_eq = re.sub(r"^(?:resuelve|el|la|sistema|de|ecuaciones|lineales)\s+", "", part, flags=re.I).strip()
            if cleaned_eq.count("=") == 1:
                split_eqs.append(cleaned_eq)
        if len(split_eqs) >= 2:
            # Discover variables
            syms: list[str] = []
            for eq in split_eqs:
                l_s, r_s = eq.split("=", 1)
                e = safe_parse(l_s) - safe_parse(r_s)
                for s in sorted(e.free_symbols, key=lambda z: z.name):
                    if s.name not in syms:
                        syms.append(s.name)
            if len(syms) >= 2:
                comp = ComputationPlan(
                    discipline="Álgebra",
                    topic="Sistema de ecuaciones",
                    method="Resolución simbólica simultánea con sustitución en cada ecuación y cruce con NumPy.",
                    operations=[OperationSpec(
                        kind="solve_system", id="answer", title="Solución del sistema",
                        formula=" ; ".join(split_eqs), equations=split_eqs, variables=syms,
                        explanation="Encuentra los valores que satisfacen simultáneamente todas las ecuaciones.",
                    )],
                    targets=["answer"],
                    hook="¿Qué valores satisfacen todas las ecuaciones al mismo tiempo?",
                    principle="Un sistema de ecuaciones exige hallar un conjunto de variables que haga verdaderas todas las igualdades a la vez.",
                    mistake="Sustituye la solución final en cada una de las ecuaciones originales, no solo en una.",
                    assumptions=["Buscamos soluciones en los números reales."],
                )
                return _make_plan(subject="math", level=level, comp=comp, inputs={"system": Datum(label="Sistema", value=" ; ".join(split_eqs), evidence=split_eqs[0])})

    # General single equation (exponential, log, radical, trig, rational, etc.)
    if text.count("=") == 1 and re.search(r"\b(?:resuelve|despeja|ecuación|halla|encuentra)\b", text, re.I):
        # Avoid hijacking physics word problems with 'g = 9.8'
        if re.search(r"\b(?:m/s|kg|metros?|segundos?|voltios?|amperios?|ohmios?|kelvin|newtons?|julios?)\b", text, re.I):
            return None
        eq_m = re.search(r"([+\-−\d.a-zA-Z²³^*()/√ ]+=[+\-−\d.a-zA-Z²³^*()/√ ]+)", text)
        if not eq_m:
            return None
        eq_str = eq_m.group(1).strip().rstrip(".?")
        # Strip leading Spanish words accidentally matched before equation
        eq_str = re.sub(r"^(?:resuelve|ecuación|la|el|para)\s+", "", eq_str, flags=re.I).strip()
        l_s, r_s = eq_str.split("=", 1)
        expr_diff = safe_parse(l_s) - safe_parse(r_s)
        free = sorted(s.name for s in expr_diff.free_symbols)
        if len(free) != 1:
            return None
        var = free[0]
        comp = ComputationPlan(
            discipline="Álgebra",
            topic="Ecuación simbólica",
            method="Resolución simbólica en SymPy con comprobación directa por sustitución.",
            operations=[OperationSpec(
                kind="solve_equation", id="answer", title=f"Solución para {var}",
                formula=eq_str, expression=eq_str, variable=var,
                explanation="Despeja la incógnita y sustituye cada raíz real en la ecuación original.",
            )],
            targets=["answer"],
            hook="¿Qué valor real hace verdadera esta igualdad?",
            principle="Transforma la ecuación mediante operaciones equivalentes hasta aislar la incógnita y comprueba las raíces en el dominio original.",
            mistake="En ecuaciones con raíces, logaritmos o denominadores, descarta siempre las soluciones extrañas fuera del dominio.",
            assumptions=["Soluciones en los números reales."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={"equation": Datum(label="Ecuación", value=eq_str, evidence=eq_str)})
    return None


def _plan_stats_prob_geom(text: str, level: str) -> Plan | None:
    # Combinatorics: C(n,k), P(n,k), combinaciones de N tomados de K
    m_comb = re.search(r"\bC\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)|combinaciones\s+de\s+(\d+)\b.*?\b(?:en|de)\s+(\d+)", text, re.I)
    if m_comb:
        n_s = m_comb.group(1) or m_comb.group(3)
        k_s = m_comb.group(2) or m_comb.group(4)
        comp = ComputationPlan(
            discipline="Combinatoria y probabilidad",
            topic="Combinaciones",
            method="Cálculo combinatorio exacto verificado por fórmula factorial.",
            operations=[OperationSpec(
                kind="statistics_probability", id="answer", title="Combinaciones C(n, k)",
                formula="C(n, k) = n! / (k! · (n − k)!)", action="combinations",
                params=[KeyValue(key="n", value=n_s), KeyValue(key="k", value=k_s)],
                explanation="Cuenta subconjuntos de tamaño k sin importar el orden.",
            )],
            targets=["answer"],
            hook="¿De cuántas formas podemos elegir este grupo sin importar el orden?",
            principle="Las combinaciones cuentan selecciones donde el orden no distingue un resultado de otro.",
            mistake="Divide por k! para no contar repetidas las distintas permutaciones del mismo grupo.",
            assumptions=["Selección sin repetición y sin orden."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={
            "n": Datum(label="Total n", value=float(n_s), evidence=n_s),
            "k": Datum(label="Elegidos k", value=float(k_s), evidence=k_s),
        })

    m_perm = re.search(r"\bP\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)|permutaciones\s+de\s+(\d+)\b.*?\b(?:en|de)\s+(\d+)", text, re.I)
    if m_perm:
        n_s = m_perm.group(1) or m_perm.group(3)
        k_s = m_perm.group(2) or m_perm.group(4)
        comp = ComputationPlan(
            discipline="Combinatoria y probabilidad",
            topic="Permutaciones",
            method="Cálculo exacto de permutaciones verificado por factoriales.",
            operations=[OperationSpec(
                kind="statistics_probability", id="answer", title="Permutaciones P(n, k)",
                formula="P(n, k) = n! / (n − k)!", action="permutations",
                params=[KeyValue(key="n", value=n_s), KeyValue(key="k", value=k_s)],
                explanation="Cuenta arreglos ordenados de k elementos tomados de n.",
            )],
            targets=["answer"],
            hook="¿Cuántos ordenamientos distintos podemos formar?",
            principle="Las permutaciones cuentan selecciones donde cambiar el orden genera un resultado distinto.",
            mistake="No confundas permutaciones (importa el orden) con combinaciones (no importa el orden).",
            assumptions=["Selección sin repetición donde el orden importa."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={
            "n": Datum(label="Total n", value=float(n_s), evidence=n_s),
            "k": Datum(label="Elegidos k", value=float(k_s), evidence=k_s),
        })

    # Binomial distribution
    if re.search(r"\bbinomial\b", text, re.I):
        mn = re.search(r"\bn\s*=\s*(\d+)", text, re.I)
        mk = re.search(r"\bk\s*=\s*(\d+)", text, re.I)
        mp = re.search(r"\bp\s*=\s*(0(?:[.,]\d+)?|1(?:[.,]0+)?)", text, re.I)
        if mn and mk and mp:
            n_s, k_s, p_s = mn.group(1), mk.group(1), mp.group(1).replace(",", ".")
            cdf = bool(re.search(r"acumulad|como\s+máximo|a\s+lo\s+sumo|<=", text, re.I))
            comp = ComputationPlan(
                discipline="Estadística y probabilidad",
                topic="Distribución binomial",
                method="Evaluación de la distribución binomial (SciPy) verificada mediante fórmula combinatoria.",
                operations=[OperationSpec(
                    kind="statistics_probability", id="answer",
                    title="Probabilidad binomial acumulada" if cdf else "Probabilidad binomial puntual",
                    formula="P(X ≤ k) = ∑ C(n,i) pⁱ (1−p)ⁿ⁻ⁱ" if cdf else "P(X = k) = C(n,k) pᵏ (1−p)ⁿ⁻ᵏ",
                    action="binomial_cdf" if cdf else "binomial_pmf",
                    params=[KeyValue(key="n", value=n_s), KeyValue(key="k", value=k_s), KeyValue(key="p", value=p_s)],
                    explanation="Combina el número de secuencias posibles con la probabilidad de cada secuencia.",
                )],
                targets=["answer"],
                hook="¿Cuál es la probabilidad de obtener exactamente estos éxitos?",
                principle="La distribución binomial modela el número de éxitos en ensayos independientes con probabilidad constante.",
                mistake="Verifica que p esté entre 0 y 1 y distingue entre P(X = k) y P(X ≤ k).",
                assumptions=["Ensayos de Bernoulli independientes con igual probabilidad p."],
            )
            return _make_plan(subject="math", level=level, comp=comp, inputs={
                "n": Datum(label="Ensayos n", value=float(n_s), evidence=mn.group(0)),
                "k": Datum(label="Éxitos k", value=float(k_s), evidence=mk.group(0)),
                "p": Datum(label="Probabilidad p", value=float(p_s), evidence=mp.group(0)),
            })

    # Geometry: Right triangle hypotenuse / Pitágoras
    if re.search(r"\b(?:triángulo\s+rectángulo|pitágoras|catetos?|hipotenusa)\b", text, re.I):
        lens = _find_all_measurements(text, r"km|cm|mm|metros?|m")
        if len(lens) >= 2:
            a, b = lens[0], lens[1]
            comp = ComputationPlan(
                discipline="Geometría y trigonometría",
                topic="Teorema de Pitágoras",
                method="Cálculo de la hipotenusa en triángulo rectángulo con verificación cuadrática inversa.",
                operations=[OperationSpec(
                    kind="geometry_trig", id="answer", title="Hipotenusa",
                    formula="c = √(a² + b²)", action="hypotenuse", output_unit="m",
                    params=[KeyValue(key="a", value="a"), KeyValue(key="b", value="b")],
                    explanation="Suma los cuadrados de los catetos en unidades SI y extrae la raíz cuadrada.",
                )],
                targets=["answer"],
                hook="¿Cuánto mide el lado más largo de este triángulo rectángulo?",
                principle="En todo triángulo rectángulo el cuadrado de la hipotenusa iguala la suma de los cuadrados de los catetos.",
                mistake="Expresa ambos catetos en la misma unidad antes de elevar al cuadrado.",
                assumptions=["Triángulo rectángulo en geometría euclidiana."],
            )
            return _make_plan(subject="math", level=level, comp=comp, inputs={
                "a": _datum("Cateto a", a[2], a[3], a[4]),
                "b": _datum("Cateto b", b[2], b[3], b[4]),
            })

    # Geometry: Sphere volume
    if re.search(r"\besfera\b", text, re.I) and re.search(r"\bvolumen\b", text, re.I):
        rad = _first_meas(text, r"km|cm|mm|metros?|m")
        if rad:
            comp = ComputationPlan(
                discipline="Geometría",
                topic="Volumen de la esfera",
                method="Cálculo del volumen esférico con recuperación inversa del radio.",
                operations=[OperationSpec(
                    kind="geometry_trig", id="answer", title="Volumen de la esfera",
                    formula="V = (4/3)·π·r³", action="sphere_volume", output_unit="m³",
                    params=[KeyValue(key="r", value="r")],
                    explanation="Eleva el radio en metros al cubo y multiplica por (4/3)·π.",
                )],
                targets=["answer"],
                hook="¿Cuánto espacio encierra esta esfera?",
                principle="El volumen de una esfera crece con el cubo de su radio.",
                mistake="No confundas el radio con el diámetro ni olvides elevar al cubo.",
                assumptions=["Esfera sólida perfecta en geometría euclidiana."],
            )
            return _make_plan(subject="math", level=level, comp=comp, inputs={"r": _datum("Radio", rad[2], rad[3], rad[4])})

    # Analytic geometry: distance between 2 points
    pts = re.findall(r"\(\s*([+\-−]?\d+(?:[.,]\d+)?)\s*,\s*([+\-−]?\d+(?:[.,]\d+)?)\s*\)", text)
    if len(pts) == 2 and re.search(r"\bdistancia\b", text, re.I):
        x1, y1 = (parse_number_literal(v) for v in pts[0])
        x2, y2 = (parse_number_literal(v) for v in pts[1])
        comp = ComputationPlan(
            discipline="Geometría analítica",
            topic="Distancia entre dos puntos",
            method="Fórmula de distancia euclidiana con comprobación pitagórica.",
            operations=[OperationSpec(
                kind="geometry_trig", id="answer", title="Distancia entre puntos",
                formula="d = √((x₂ − x₁)² + (y₂ − y₁)²)", action="distance_2d",
                params=[KeyValue(key="x1", value="x1"), KeyValue(key="y1", value="y1"),
                        KeyValue(key="x2", value="x2"), KeyValue(key="y2", value="y2")],
                explanation="Calcula las diferencias en cada eje, elévalas al cuadrado, súmalas y toma la raíz.",
            )],
            targets=["answer"],
            hook="¿Qué distancia en línea recta separa estos dos puntos?",
            principle="La distancia entre dos puntos en el plano aplica el teorema de Pitágoras a sus diferencias de coordenadas.",
            mistake="Cuida los signos al restar coordenadas negativas.",
            assumptions=["Plano cartesiano euclidiano."],
        )
        return _make_plan(subject="math", level=level, comp=comp, inputs={
            "x1": Datum(label="x₁", value=x1, evidence=pts[0][0]),
            "y1": Datum(label="y₁", value=y1, evidence=pts[0][1]),
            "x2": Datum(label="x₂", value=x2, evidence=pts[1][0]),
            "y2": Datum(label="y₂", value=y2, evidence=pts[1][1]),
        })
    return None


def _plan_physics_general(text: str, level: str) -> Plan | None:
    # 0. Force vector decomposition into horizontal & vertical components (F, theta -> Fx, Fy)
    if (
        re.search(r"\b(?:fuerza|tir[oó]n|tensi[oó]n|jala|empuja|arrastra)\b", text, re.I)
        and re.search(r"\b(?:[áa]ngulo|cuerda|horizontal|vertical|componentes?|suelo|elevar)\b", text, re.I)
        and not re.search(r"\bplano\s+inclinado\b", text, re.I)
    ):
        force = _first_meas(text, r"kN|mN|newtons?|N")
        ang = _first_meas(text, r"°|º|grados?|rad")
        if force and ang:
            deg_val = ang[0] if ang[1].lower() in ("°", "º", "grado", "grados") else math.degrees(ang[2])
            if 0 < deg_val <= 360:
                wrt_vertical = bool(re.search(r"\bcon\s+la\s+vertical\b", text, re.I))
                fx_expr = "F * sin(theta)" if wrt_vertical else "F * cos(theta)"
                fy_expr = "F * cos(theta)" if wrt_vertical else "F * sin(theta)"
                fx_form = "Fx = F · sin(θ)" if wrt_vertical else "Fx = F · cos(θ)"
                fy_form = "Fy = F · cos(θ)" if wrt_vertical else "Fy = F · sin(θ)"
                theta_datum = (
                    _datum("Ángulo de la cuerda", ang[0], "°", ang[4])
                    if ang[1].lower() in ("°", "º", "grado", "grados")
                    else _datum("Ángulo de la cuerda", ang[2], "rad", ang[4])
                )
                ops = [
                    OperationSpec(
                        kind="evaluate_formula", id="Fx", title="Componente horizontal de la fuerza",
                        formula=fx_form, expression=fx_expr, target_symbol="Fx", output_unit="N",
                        explanation="Proyección horizontal de la fuerza aplicada que tiende a mover el objeto a lo largo del suelo.",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="Fy", title="Componente vertical de la fuerza",
                        formula=fy_form, expression=fy_expr, target_symbol="Fy", output_unit="N",
                        explanation="Proyección vertical de la fuerza aplicada que tiende a levantar el objeto del suelo.",
                    ),
                ]
                comp = ComputationPlan(
                    discipline="Mecánica vectorial",
                    topic="Componentes rectangulares de una fuerza",
                    method="Descomposición trigonométrica de un vector fuerza en sus componentes horizontal y vertical.",
                    operations=ops, targets=["Fx", "Fy"],
                    hook="¿Cómo se reparte esta fuerza inclinada entre mover y levantar?",
                    principle="Una fuerza inclinada produce simultáneamente un empuje horizontal Fx que desliza y una fuerza vertical Fy que aligera el apoyo.",
                    mistake="Usa el coseno para el eje adyacente al ángulo y el seno para el eje opuesto, conservando el ángulo en grados.",
                    assumptions=[f"Ángulo medido respecto a {'la vertical' if wrt_vertical else 'el suelo horizontal'}."],
                )
                return _make_plan(subject="physics", level=level, comp=comp, inputs={
                    "F": _datum("Fuerza aplicada", force[2], force[3], force[4]),
                    "theta": theta_datum,
                })

    # 1. Multi-step dynamics: Force + Mass (+ optional Time) -> Acceleration -> Final Velocity -> Kinetic Energy
    if re.search(r"\bfuerza\b", text, re.I) and re.search(r"\b(?:aceleración|velocidad\s+final|energía\s+cinética)\b", text, re.I):
        mass = _first_meas(text, r"kg|kilogramos?|g|gramos?")
        force = _first_meas(text, r"kN|mN|newtons?|N")
        time_m = _first_meas(text, r"segundos?|minutos?|min|s")
        if mass and force and time_m:
            ops = [
                OperationSpec(
                    kind="evaluate_formula", id="acceleration", title="Aceleración neta",
                    formula="a = F / m", expression="F / m", target_symbol="a", output_unit="m/s²",
                    explanation="Aplica la segunda ley de Newton despejando la aceleración.",
                ),
                OperationSpec(
                    kind="evaluate_formula", id="v_final", title="Velocidad final",
                    formula="v_f = v₀ + a · t", expression="v0 + a * t", target_symbol="v_f", output_unit="m/s",
                    explanation="Integra la aceleración constante durante el intervalo de tiempo.",
                ),
            ]
            targets = ["acceleration", "v_final"]
            if re.search(r"energía\s+cinética", text, re.I):
                ops.append(OperationSpec(
                    kind="evaluate_formula", id="kinetic_energy", title="Energía cinética final",
                    formula="E_k = ½ · m · v_f²", expression="0.5 * m * v_f**2", target_symbol="E_k", output_unit="J",
                    explanation="Calcula la energía cinética asociada a la velocidad final alcanzada.",
                ))
                targets.append("kinetic_energy")
            v0_m = _first_meas(text, r"m/s|km/h|cm/s")
            v0_val = v0_m[2] if v0_m else 0.0
            comp = ComputationPlan(
                discipline="Mecánica clásica (dinámica y energía)",
                topic="Dinámica con aceleración y energía",
                method="Encadenamiento de la segunda ley de Newton, cinemática MRUA y energía cinética.",
                operations=ops, targets=targets,
                hook="¿Cómo transforma una fuerza constante el movimiento y la energía del bloque?",
                principle="La fuerza neta determina la aceleración (F=ma), que a su vez fija la velocidad alcanzada y su energía cinética.",
                mistake="Encadena cada magnitud en unidades SI antes de elevar la velocidad al cuadrado.",
                assumptions=["Fuerza neta constante en línea recta sin rozamiento."],
            )
            inputs = {
                "m": _datum("Masa", mass[2], mass[3], mass[4]),
                "F": _datum("Fuerza neta", force[2], force[3], force[4]),
                "t": _datum("Tiempo", time_m[2], time_m[3], time_m[4]),
                "v0": _datum("Velocidad inicial", v0_val, "m/s", v0_m[4]) if v0_m else Datum(label="Velocidad inicial", value=0.0, unit="m/s", source="supuesto"),
            }
            return _make_plan(subject="physics", level=level, comp=comp, inputs=inputs)
        if mass and force and re.search(r"\bcalcul\w*\s+(?:la\s+)?aceleración\b|\baceleración\s+del\s+objeto\b", text, re.I):
            comp = ComputationPlan(
                discipline="Mecánica clásica (dinámica)",
                topic="Segunda ley de Newton",
                method="Despeje de la aceleración a = F / m a partir de la segunda ley de Newton.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="acceleration", title="Aceleración del objeto",
                    formula="a = F / m", expression="F / m", target_symbol="a", output_unit="m/s²",
                    explanation="Divide la fuerza neta entre la masa del objeto.",
                )],
                targets=["acceleration"],
                hook="¿Qué aceleración produce esta fuerza sobre el objeto?",
                principle="La segunda ley de Newton establece que la aceleración es proporcional a la fuerza neta e inversamente proporcional a la masa.",
                mistake="Verifica que la fuerza esté en newtons y la masa en kilogramos.",
                assumptions=["Movimiento rectilíneo sin fuerzas de fricción adicionales."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "m": _datum("Masa", mass[2], mass[3], mass[4]),
                "F": _datum("Fuerza neta", force[2], force[3], force[4]),
            })

    # 2. MRU inverse: speed + distance -> time, OR distance + time -> speed
    if re.search(r"\b(?:velocidad\s+constante|rapidez\s+constante|mru|movimiento\s+rectilíneo\s+uniforme)\b", text, re.I):
        spd = _first_meas(text, r"m/s|km/h|cm/s|metros?\s+por\s+segundo")
        dist = _first_meas(text, r"kilómetros?|metros?|km|cm|mm|m")
        tm = _first_meas(text, r"horas?|minutos?|segundos?|min|h|s")
        ask_time = bool(re.search(r"\b(?:tiempo|cuánto\s+tarda|duración)\b", text, re.I))
        ask_speed = bool(re.search(r"\b(?:calcula|halla|determina)\s+(?:la\s+)?(?:velocidad|rapidez)\b", text, re.I))
        if ask_time and spd and dist:
            comp = ComputationPlan(
                discipline="Cinemática (MRU)",
                topic="Tiempo en movimiento rectilíneo uniforme",
                method="Despeje del tiempo t = d / v en unidades SI con verificación inversa.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="time", title="Tiempo recorrido",
                    formula="t = d / v", expression="d / v", target_symbol="t", output_unit="s",
                    explanation="Divide la distancia recorrida entre la rapidez constante.",
                )],
                targets=["time"],
                hook="¿Cuánto tarda en recorrer esta distancia a ritmo constante?",
                principle="Con rapidez constante, el tiempo requerido es directamente proporcional a la distancia e inversamente proporcional a la rapidez.",
                mistake="Convierte primero kilómetros a metros y km/h a m/s para mantener coherencia de unidades.",
                assumptions=["Rapidez constante en línea recta."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "v": _datum("Rapidez", spd[2], spd[3], spd[4]),
                "d": _datum("Distancia", dist[2], dist[3], dist[4]),
            })
        if ask_speed and dist and tm:
            comp = ComputationPlan(
                discipline="Cinemática (MRU)",
                topic="Rapidez en movimiento rectilíneo uniforme",
                method="Cálculo de rapidez v = d / t en unidades SI.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="speed", title="Rapidez constante",
                    formula="v = d / t", expression="d / t", target_symbol="v", output_unit="m/s",
                    explanation="Divide la distancia entre el tiempo transcurrido.",
                )],
                targets=["speed"],
                hook="¿Con qué rapidez constante se desplazó el móvil?",
                principle="En un MRU la rapidez coincide con la razón constante entre distancia y tiempo.",
                mistake="Verifica que distancia y tiempo estén en metros y segundos.",
                assumptions=["Rapidez constante durante todo el trayecto."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "d": _datum("Distancia", dist[2], dist[3], dist[4]),
                "t": _datum("Tiempo", tm[2], tm[3], tm[4]),
            })

    # 3. MRUA kinematics: v0 (or reposo) + acceleration + time -> v_f and distance
    if re.search(r"\b(?:aceleración|mrua|uniformemente\s+acelerado)\b", text, re.I) and not re.search(r"\bfuerza\b", text, re.I):
        acc = _first_meas(text, r"m/s²|m/s\^2|cm/s²|metros?\s+por\s+segundo\s+al\s+cuadrado")
        tm = _first_meas(text, r"segundos?|minutos?|min|s")
        v0_m = _first_meas(text, r"m/s|km/h|cm/s")
        if acc and tm and (v0_m or re.search(r"\breposo\b", text, re.I)):
            v0_val = v0_m[2] if v0_m else 0.0
            ops = [
                OperationSpec(
                    kind="evaluate_formula", id="v_final", title="Velocidad final",
                    formula="v_f = v₀ + a·t", expression="v0 + a * t", target_symbol="v_f", output_unit="m/s",
                    explanation="Suma a la velocidad inicial el incremento producido por la aceleración.",
                ),
                OperationSpec(
                    kind="evaluate_formula", id="distance", title="Distancia recorrida",
                    formula="d = v₀·t + ½·a·t²", expression="v0 * t + 0.5 * a * t**2", target_symbol="d", output_unit="m",
                    explanation="Combina el avance por velocidad inicial con el desplazamiento acelerado.",
                ),
            ]
            comp = ComputationPlan(
                discipline="Cinemática (MRUA)",
                topic="Movimiento rectilíneo uniformemente acelerado",
                method="Aplicación de las ecuaciones cinemáticas de aceleración constante en SI.",
                operations=ops, targets=["v_final", "distance"],
                hook="¿Qué velocidad y distancia alcanza con aceleración constante?",
                principle="Con aceleración constante, la velocidad crece linealmente con el tiempo y la distancia de forma cuadrática.",
                mistake="Recuerda elevar el tiempo al cuadrado y multiplicar por ½ en el término de aceleración.",
                assumptions=["Aceleración constante en una dimensión."],
            )
            inputs = {
                "a": _datum("Aceleración", acc[2], acc[3], acc[4]),
                "t": _datum("Tiempo", tm[2], tm[3], tm[4]),
                "v0": _datum("Velocidad inicial", v0_val, "m/s", v0_m[4]) if v0_m else Datum(label="Velocidad inicial", value=0.0, unit="m/s", source="supuesto"),
            }
            return _make_plan(subject="physics", level=level, comp=comp, inputs=inputs)

    # 4. Inclined plane (frictionless): angle (+ optional mass) -> acceleration & normal force
    if re.search(r"\bplano\s+inclinado\b", text, re.I):
        ang = _first_meas(text, r"°|º|grados?|rad")
        mass = _first_meas(text, r"kg|kilogramos?|g|gramos?")
        if ang:
            ops = [OperationSpec(
                kind="evaluate_formula", id="acceleration", title="Aceleración por el plano",
                formula="a = g · sin(θ)", expression="g * sin(theta)", target_symbol="a", output_unit="m/s²",
                explanation="Proyecta el peso a lo largo del plano inclinado.",
            )]
            targets = ["acceleration"]
            inputs = {"theta": _datum("Ángulo de inclinación", ang[0], "°", ang[4]) if ang[1].lower() in ("°", "º", "grado", "grados") else _datum("Ángulo de inclinación", ang[2], "rad", ang[4])}
            if mass:
                ops.append(OperationSpec(
                    kind="evaluate_formula", id="normal_force", title="Fuerza normal",
                    formula="N = m · g · cos(θ)", expression="m * g * cos(theta)", target_symbol="N", output_unit="N",
                    explanation="Equilibra la componente perpendicular del peso con la reacción normal.",
                ))
                targets.append("normal_force")
                inputs["m"] = _datum("Masa", mass[2], mass[3], mass[4])
            comp = ComputationPlan(
                discipline="Mecánica clásica",
                topic="Plano inclinado sin fricción",
                method="Descomposición de fuerzas en ejes paralelo y perpendicular al plano.",
                constants=["g"], operations=ops, targets=targets,
                hook="¿Con qué aceleración desciende el bloque por la rampa?",
                principle="Sobre un plano inclinado sin rozamiento, la componente del peso paralela a la superficie acelera al bloque independientemente de su masa.",
                mistake="No intercambies seno y coseno: el seno corresponde a la componente paralela al plano y el coseno a la normal.",
                assumptions=["Sin fricción y gravedad constante de 9.8 m/s²."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs=inputs)
        if mass and force and re.search(r"\bcalcul\w*\s+(?:la\s+)?aceleración\b|\baceleración\s+del\s+objeto\b", text, re.I):
            comp = ComputationPlan(
                discipline="Mecánica clásica (dinámica)",
                topic="Segunda ley de Newton",
                method="Despeje de la aceleración a = F / m a partir de la segunda ley de Newton.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="acceleration", title="Aceleración del objeto",
                    formula="a = F / m", expression="F / m", target_symbol="a", output_unit="m/s²",
                    explanation="Divide la fuerza neta entre la masa del objeto.",
                )],
                targets=["acceleration"],
                hook="¿Qué aceleración produce esta fuerza sobre el objeto?",
                principle="La segunda ley de Newton establece que la aceleración es proporcional a la fuerza neta e inversamente proporcional a la masa.",
                mistake="Verifica que la fuerza esté en newtons y la masa en kilogramos.",
                assumptions=["Movimiento rectilíneo sin fuerzas de fricción adicionales."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "m": _datum("Masa", mass[2], mass[3], mass[4]),
                "F": _datum("Fuerza neta", force[2], force[3], force[4]),
            })

    # 5. Simple pendulum (with missing-data clarification support!)
    if re.search(r"\bpéndulo(?:\s+simple)?\b", text, re.I):
        length = _first_meas(text, r"kilómetros?|metros?|centímetros?|km|cm|mm|m")
        grav = _first_meas(text, r"m/s²|m/s\^2")
        ops = [
            OperationSpec(
                kind="evaluate_formula", id="period", title="Periodo de oscilación",
                formula="T = 2π·√(L / g)", expression="2 * pi * sqrt(L / g)", target_symbol="T", output_unit="s",
                explanation="Evalúa el periodo para oscilaciones de pequeña amplitud.",
            ),
            OperationSpec(
                kind="evaluate_formula", id="frequency", title="Frecuencia",
                formula="f = 1 / T", expression="1 / T", target_symbol="f", output_unit="Hz",
                explanation="Invierte el periodo para obtener el número de oscilaciones por segundo.",
            ),
        ]
        comp = ComputationPlan(
            discipline="Oscilaciones y mecánica",
            topic="Péndulo simple",
            method="Fórmula armónica del péndulo simple T = 2π√(L/g) y frecuencia f = 1/T.",
            constants=[] if grav else ["g"], operations=ops, targets=["period", "frequency"],
            hook="¿Cuánto tarda este péndulo en completar una oscilación?",
            principle="Para ángulos pequeños, el periodo de un péndulo simple depende solo de su longitud y de la gravedad, no de la masa.",
            mistake="Expresa la longitud en metros antes de dividir entre g.",
            assumptions=["Oscilaciones de pequeña amplitud sin fricción en el pivote."],
        )
        inputs: dict[str, Datum] = {}
        missing: list[dict[str, str]] = []
        if length:
            inputs["L"] = _datum("Longitud del péndulo", length[2], length[3], length[4])
        else:
            missing.append({"field": "L", "label": "Longitud del péndulo", "question": "¿Cuál es la longitud del péndulo?", "unit": "m"})
        if grav:
            inputs["g"] = _datum("Gravedad", grav[2], grav[3], grav[4])
        return _make_plan(subject="physics", level=level, comp=comp, inputs=inputs, missing=missing)

    # 6. Ideal gas law PV = nRT (with missing-data clarification support!)
    if re.search(r"\bgas\s+ideal\b|\bPV\s*=\s*nRT\b", text, re.I):
        n_m = _first_meas(text, r"moles?|mmol|mol")
        v_m = _first_meas(text, r"litros?|mililitros?|m³|m\^3|cm³|mL|L")
        t_m = _first_meas(text, r"kelvin|°C|ºC|grados?\s+celsius|K")
        p_m = _first_meas(text, r"atmósferas?|kilopascales?|pascales?|kPa|MPa|Pa|atm|bar")
        ask_p = bool(re.search(r"\bpresión\b", text, re.I)) and not p_m
        ask_v = bool(re.search(r"\bvolumen\b", text, re.I)) and not v_m
        ask_t = bool(re.search(r"\btemperatura\b", text, re.I)) and not t_m
        ask_n = bool(re.search(r"\bmoles|cantidad\s+de\s+sustancia\b", text, re.I)) and not n_m

        target_var = "P" if ask_p else "V" if ask_v else "T" if ask_t else "n" if ask_n else "P"
        specs = {
            "P": ("pressure", "Presión del gas", "P = n·R·T / V", "n * R_gas * T / V", "Pa", ("n", "V", "T")),
            "V": ("volume", "Volumen del gas", "V = n·R·T / P", "n * R_gas * T / P", "m³", ("n", "P", "T")),
            "T": ("temperature", "Temperatura absoluta", "T = P·V / (n·R)", "P * V / (n * R_gas)", "K", ("P", "V", "n")),
            "n": ("amount", "Cantidad de sustancia", "n = P·V / (R·T)", "P * V / (R_gas * T)", "mol", ("P", "V", "T")),
        }
        op_id, op_title, formula, expr, unit, req = specs[target_var]
        found_map = {
            "n": _datum("Moles", n_m[2], n_m[3], n_m[4]) if n_m else None,
            "V": _datum("Volumen", v_m[2], v_m[3], v_m[4]) if v_m else None,
            "T": _datum("Temperatura absoluta", t_m[2], t_m[3], t_m[4]) if t_m else None,
            "P": _datum("Presión", p_m[2], p_m[3], p_m[4]) if p_m else None,
        }
        q_prompts = {
            "n": ("Moles", "¿Cuántos moles de gas hay?", "mol"),
            "V": ("Volumen", "¿Qué volumen ocupa el gas?", "L"),
            "T": ("Temperatura", "¿Cuál es la temperatura del gas?", "K"),
            "P": ("Presión", "¿Cuál es la presión del gas?", "Pa"),
        }
        inputs = {k: v for k, v in found_map.items() if k in req and v is not None}
        missing = [{"field": k, "label": q_prompts[k][0], "question": q_prompts[k][1], "unit": q_prompts[k][2]}
                   for k in req if k not in inputs]
        comp = ComputationPlan(
            discipline="Termodinámica",
            topic="Ley de los gases ideales",
            method="Ecuación de estado PV = nRT en unidades SI (Pa, m³, mol, K).",
            constants=["R_gas"],
            operations=[OperationSpec(
                kind="evaluate_formula", id=op_id, title=op_title,
                formula=formula, expression=expr, target_symbol=target_var, output_unit=unit,
                explanation="Convierte los datos al Sistema Internacional y evalúa la ecuación de estado.",
            )],
            targets=[op_id],
            hook="¿Cómo se relacionan presión, volumen y temperatura en este gas?",
            principle="La ecuación PV = nRT vincula presión, volumen, moles y temperatura absoluta mediante la constante universal R.",
            mistake="Convierte siempre litros a metros cúbicos y grados Celsius a kelvin antes de sustituir.",
            assumptions=["Comportamiento de gas ideal con R = 8.31446 J/(mol·K)."],
        )
        return _make_plan(subject="physics", level=level, comp=comp, inputs=inputs, missing=missing)

    # 7. Thin lens / optics: focal length f + object distance do -> image distance di & magnification M
    if re.search(r"\b(?:lente|espejo\s+(?:cóncavo|convexo|esférico)|distancia\s+focal)\b", text, re.I):
        f_m = re.search(rf"(?:distancia\s+focal|foco|f\s*=)\s*(?:de\s+)?({_NUM})\s*(cm|mm|metros?|m)", text, re.I)
        do_m = re.search(rf"(?:objeto\s+(?:está\s+)?(?:a\s+|a\s+una\s+distancia\s+de\s+)?|d_?o\s*=\s*)({_NUM})\s*(cm|mm|metros?|m)", text, re.I)
        if f_m and do_m:
            f_si, f_u, _ = convert_to_si(parse_number_literal(f_m.group(1)), f_m.group(2))
            do_si, do_u, _ = convert_to_si(parse_number_literal(do_m.group(1)), do_m.group(2))
            comp = ComputationPlan(
                discipline="Óptica geométrica",
                topic="Ecuación de las lentes delgadas",
                method="Aplicación de 1/f = 1/d_o + 1/d_i y aumento lateral M = −d_i/d_o.",
                operations=[
                    OperationSpec(
                        kind="evaluate_formula", id="image_distance", title="Distancia de la imagen",
                        formula="1/d_i = 1/f − 1/d_o", expression="1 / (1/f - 1/d_o)",
                        target_symbol="d_i", output_unit="m",
                        explanation="Despeja la posición de la imagen desde la ecuación de Gauss.",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="magnification", title="Aumento lateral",
                        formula="M = −d_i / d_o", expression="-d_i / d_o",
                        target_symbol="M", output_unit="",
                        explanation="El signo negativo indica una imagen invertida y la magnitud indica su escala.",
                    ),
                ],
                targets=["image_distance", "magnification"],
                hook="¿Dónde se formará la imagen y de qué tamaño será?",
                principle="La ecuación de las lentes delgadas relaciona las distancias focal, objeto e imagen mediante sus recíprocos.",
                mistake="No sumes ni restes directamente f y d_o; trabaja siempre con sus inversos 1/f y 1/d_o.",
                assumptions=["Lente delgada en aproximación paraxial."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "f": _datum("Distancia focal", f_si, f_u, f_m.group(0)),
                "d_o": _datum("Distancia del objeto", do_si, do_u, do_m.group(0)),
            })

    # 7b. Snell refraction optics: n1, n2, theta1 -> theta2
    if re.search(r"\b(?:snell|refracci[oó]n|[íi]ndice\s+de\s+refracci[oó]n)\b|\bn_?1\b", text, re.I):
        n1_m = re.search(rf"\bn_?1\s*=\s*({_NUM})", text, re.I)
        n2_m = re.search(rf"\bn_?2\s*=\s*({_NUM})", text, re.I)
        ang = _first_meas(text, r"°|º|grados?|rad")
        if n1_m and n2_m and ang:
            n1_v = parse_number_literal(n1_m.group(1))
            n2_v = parse_number_literal(n2_m.group(1))
            theta_datum = (
                _datum("Ángulo de incidencia", ang[0], "°", ang[4])
                if ang[1].lower() in ("°", "º", "grado", "grados")
                else _datum("Ángulo de incidencia", ang[2], "rad", ang[4])
            )
            comp = ComputationPlan(
                discipline="Óptica geométrica",
                topic="Ley de refracción de Snell",
                method="Despeje del ángulo refractado θ₂ = arcsin((n₁/n₂)·sin(θ₁)) en grados.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="theta2", title="Ángulo refractado",
                    formula="θ₂ = arcsin((n₁ / n₂) · sin(θ₁))",
                    expression="deg(asin((n1 / n2) * sin(theta1)))",
                    target_symbol="theta2", output_unit="°",
                    explanation="Aplica la ley de Snell y convierte el resultado a grados sexagesimales.",
                )],
                targets=["theta2"],
                hook="¿Cómo cambia la dirección del rayo al cambiar de medio?",
                principle="Al cruzar de un medio a otro, el producto n·sin(θ) se conserva en la interfaz.",
                mistake="Verifica que (n₁/n₂)·sin(θ₁) sea menor o igual que 1 para que exista refracción.",
                assumptions=["Medios homogéneos e isótropos en la interfaz."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "n1": _datum("Índice n₁", n1_v, "", n1_m.group(0)),
                "n2": _datum("Índice n₂", n2_v, "", n2_m.group(0)),
                "theta1": theta_datum,
            })

    # 8. Waves & acoustics: v = lambda * f
    if re.search(r"\b(?:onda|longitud\s+de\s+onda|frecuencia|acústic)\b", text, re.I) and not re.search(r"\bfotón|planck\b", text, re.I):
        freq = _first_meas(text, r"GHz|MHz|kHz|Hz|hercios?|hertz")
        vel = _first_meas(text, r"m/s|km/h|cm/s")
        lam = _first_meas(text, r"nm|μm|mm|cm|km|metros?|m")
        if freq and vel and not lam:
            comp = ComputationPlan(
                discipline="Ondas y acústica",
                topic="Longitud de onda y periodo",
                method="Relación fundamental de ondas v = λ · f y periodo T = 1/f.",
                operations=[
                    OperationSpec(
                        kind="evaluate_formula", id="wavelength", title="Longitud de onda",
                        formula="λ = v / f", expression="v / f", target_symbol="lam", output_unit="m",
                        explanation="Divide la rapidez de propagación entre la frecuencia.",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="period", title="Periodo de la onda",
                        formula="T = 1 / f", expression="1 / f", target_symbol="T", output_unit="s",
                        explanation="Calcula el inverso de la frecuencia.",
                    ),
                ],
                targets=["wavelength", "period"],
                hook="¿Qué distancia recorre esta onda en cada ciclo?",
                principle="La longitud de onda es el cociente entre la rapidez de propagación y la frecuencia.",
                mistake="Convierte kHz o MHz a hercios (Hz) antes de dividir.",
                assumptions=["Medio homogéneo no dispersivo con rapidez constante."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "f": _datum("Frecuencia", freq[2], freq[3], freq[4]),
                "v": _datum("Rapidez de onda", vel[2], vel[3], vel[4]),
            })
        if freq and lam and not vel:
            comp = ComputationPlan(
                discipline="Ondas y acústica",
                topic="Rapidez de propagación de una onda",
                method="Relación fundamental de ondas v = λ · f.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="wave_speed", title="Rapidez de propagación",
                    formula="v = λ · f", expression="lam * f", target_symbol="v", output_unit="m/s",
                    explanation="Multiplica la longitud de onda en metros por la frecuencia en hercios.",
                )],
                targets=["wave_speed"],
                hook="¿A qué rapidez viaja esta onda?",
                principle="Una onda avanza una longitud de onda completa en cada periodo, por lo que v = λ · f.",
                mistake="Usa metros y hercios para obtener el resultado en m/s.",
                assumptions=["Onda periódica en medio homogéneo."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "f": _datum("Frecuencia", freq[2], freq[3], freq[4]),
                "lam": _datum("Longitud de onda", lam[2], lam[3], lam[4]),
            })

    # 9. Modern physics: Photon energy E = h*c/lambda or E = h*f
    if re.search(r"\bfotón|fotones|planck|efecto\s+fotoeléctrico\b", text, re.I):
        lam = _first_meas(text, r"nm|μm|pm|mm|cm|m")
        freq = _first_meas(text, r"GHz|MHz|kHz|Hz|hercios?")
        if lam:
            comp = ComputationPlan(
                discipline="Física moderna",
                topic="Energía de un fotón",
                method="Relación de Planck-Einstein E = h·c / λ usando constantes CODATA SI.",
                constants=["h_planck", "c"],
                operations=[OperationSpec(
                    kind="evaluate_formula", id="energy", title="Energía del fotón",
                    formula="E = h · c / λ", expression="h_planck * c / lam", target_symbol="E", output_unit="J",
                    explanation="Convierte la longitud de onda a metros y evalúa h·c/λ.",
                )],
                targets=["energy"],
                hook="¿Cuánta energía transporta un fotón de esta longitud de onda?",
                principle="La energía de un fotón es inversamente proporcional a su longitud de onda: menor longitud de onda implica mayor energía.",
                mistake="Convierte nanómetros (10⁻⁹ m) a metros antes de sustituir en la ecuación.",
                assumptions=["Propagación en el vacío con constantes h y c exactas del SI."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={"lam": _datum("Longitud de onda", lam[2], lam[3], lam[4])})
        if freq:
            comp = ComputationPlan(
                discipline="Física moderna",
                topic="Energía de un fotón",
                method="Relación de Planck E = h · f en unidades SI.",
                constants=["h_planck"],
                operations=[OperationSpec(
                    kind="evaluate_formula", id="energy", title="Energía del fotón",
                    formula="E = h · f", expression="h_planck * f", target_symbol="E", output_unit="J",
                    explanation="Multiplica la constante de Planck por la frecuencia en hercios.",
                )],
                targets=["energy"],
                hook="¿Cuánta energía corresponde a un cuanto de esta frecuencia?",
                principle="Cada fotón transporta una energía proporcional a su frecuencia según E = h·f.",
                mistake="Expresa la frecuencia en Hz (s⁻¹) para obtener la energía en julios.",
                assumptions=["Constante de Planck exacta del SI."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={"f": _datum("Frecuencia", freq[2], freq[3], freq[4])})

    # 10. Electromagnetism: Capacitor charge & energy (Q = C*V, U = 1/2*C*V^2)
    if re.search(r"\b(?:capacitor|condensador|capacitancia)\b", text, re.I):
        cap = _first_meas(text, r"μF|uF|mF|nF|pF|faradios?|F")
        volt = _first_meas(text, r"kV|mV|voltios?|V")
        if cap and volt:
            comp = ComputationPlan(
                discipline="Electromagnetismo",
                topic="Carga y energía en un capacitor",
                method="Relaciones Q = C·V y U = ½·C·V² en unidades SI.",
                operations=[
                    OperationSpec(
                        kind="evaluate_formula", id="charge", title="Carga almacenada",
                        formula="Q = C · V", expression="C * V", target_symbol="Q", output_unit="C",
                        explanation="Multiplica la capacitancia en faradios por la diferencia de potencial.",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="energy", title="Energía electrostática",
                        formula="U = ½ · C · V²", expression="0.5 * C * V**2", target_symbol="U", output_unit="J",
                        explanation="Calcula la energía almacenada en el campo eléctrico del capacitor.",
                    ),
                ],
                targets=["charge", "energy"],
                hook="¿Cuánta carga y energía almacena este capacitor?",
                principle="Un capacitor almacena carga proporcional al voltaje y energía proporcional al cuadrado del voltaje.",
                mistake="Convierte microfaradios (μF = 10⁻⁶ F) a faradios antes de calcular.",
                assumptions=["Capacitor ideal de capacitancia constante."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "C": _datum("Capacitancia", cap[2], cap[3], cap[4]),
                "V": _datum("Voltaje", volt[2], volt[3], volt[4]),
            })

    # 11. Electromagnetism: Coulomb's law
    if re.search(r"\b(?:coulomb|fuerza\s+eléctrica|cargas?\s+puntual)\b", text, re.I):
        charges = _find_all_measurements(text, r"μC|uC|mC|nC|pC|coulombs?|C")
        dist = _first_meas(text, r"km|cm|mm|metros?|m")
        if len(charges) >= 2 and dist:
            q1, q2 = charges[0], charges[1]
            comp = ComputationPlan(
                discipline="Electromagnetismo",
                topic="Ley de Coulomb",
                method="Fuerza electrostática F = k_e·|q₁·q₂|/r² en el vacío.",
                constants=["k_e"],
                operations=[OperationSpec(
                    kind="evaluate_formula", id="force", title="Magnitud de la fuerza eléctrica",
                    formula="F = k_e · |q₁ · q₂| / r²", expression="k_e * abs(q1 * q2) / r**2",
                    target_symbol="F", output_unit="N",
                    explanation="Sustituye las cargas en coulombs y la distancia en metros al cuadrado.",
                )],
                targets=["force"],
                hook="¿Con qué intensidad interactúan estas dos cargas eléctricas?",
                principle="La ley de Coulomb establece que la fuerza eléctrica es proporcional al producto de las cargas e inversamente proporcional al cuadrado de la distancia.",
                mistake="No olvides convertir μC a C y cm a m, ni elevar la distancia al cuadrado.",
                assumptions=["Cargas puntuales en el vacío."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "q1": _datum("Carga q₁", q1[2], q1[3], q1[4]),
                "q2": _datum("Carga q₂", q2[2], q2[3], q2[4]),
                "r": _datum("Distancia", dist[2], dist[3], dist[4]),
            })

    # 12. Hooke's law (spring)
    if re.search(r"\b(?:hooke|resorte|muelle)\b", text, re.I):
        k_m = _first_meas(text, r"kN/m|N/cm|N/m")
        x_m = _first_meas(text, r"cm|mm|metros?|m")
        if k_m and x_m:
            comp = ComputationPlan(
                discipline="Mecánica clásica",
                topic="Ley de Hooke y energía elástica",
                method="Cálculo de fuerza elástica F = k·x y energía potencial U = ½·k·x².",
                operations=[
                    OperationSpec(
                        kind="evaluate_formula", id="force", title="Fuerza elástica",
                        formula="F = k · x", expression="k * x", target_symbol="F", output_unit="N",
                        explanation="Multiplica la constante elástica por el estiramiento en metros.",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="elastic_energy", title="Energía potencial elástica",
                        formula="U = ½ · k · x²", expression="0.5 * k * x**2", target_symbol="U", output_unit="J",
                        explanation="Calcula el trabajo almacenado en el resorte deformado.",
                    ),
                ],
                targets=["force", "elastic_energy"],
                hook="¿Qué fuerza y energía almacena este resorte al deformarse?",
                principle="En el régimen elástico, la fuerza restauradora es proporcional a la deformación y la energía crece con su cuadrado.",
                mistake="Convierte centímetros a metros antes de aplicar F = k·x.",
                assumptions=["Resorte ideal dentro de su límite elástico."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "k": _datum("Constante elástica", k_m[2], k_m[3], k_m[4]),
                "x": _datum("Deformación", x_m[2], x_m[3], x_m[4]),
            })

    # 13. Calorimetry Q = m * c * dT
    if re.search(r"\b(?:calorimetr|calor\s+específico|cantidad\s+de\s+calor|calentar)\b", text, re.I):
        mass = _first_meas(text, r"kg|kilogramos?|g|gramos?")
        c_m = _first_meas(text, r"J/\(kg[·*]K\)|J/\(kg[·*]°C\)|J/\(g[·*]°C\)|kJ/\(kg[·*]K\)")
        temps = _find_all_measurements(text, r"°C|ºC|K|grados?\s+celsius")
        if mass and c_m and temps:
            if len(temps) >= 2:
                dt_val = abs(temps[1][2] - temps[0][2])
                dt_ev = f"{temps[0][4]} → {temps[1][4]}"
            else:
                dt_val = abs(temps[0][0])
                dt_ev = temps[0][4]
            comp = ComputationPlan(
                discipline="Termodinámica",
                topic="Calorimetría sensible",
                method="Transferencia de calor Q = m·c·ΔT en unidades SI.",
                operations=[OperationSpec(
                    kind="evaluate_formula", id="heat", title="Calor transferido",
                    formula="Q = m · c · ΔT", expression="m * c_esp * dT", target_symbol="Q", output_unit="J",
                    explanation="Multiplica masa, calor específico y cambio de temperatura.",
                )],
                targets=["heat"],
                hook="¿Cuánta energía térmica se necesita para cambiar esta temperatura?",
                principle="Sin cambio de fase, el calor absorbido o cedido es proporcional a la masa, al calor específico y al cambio de temperatura.",
                mistake="Un cambio de temperatura ΔT tiene la misma magnitud en °C que en K, pero la masa y el calor específico deben compartir unidades.",
                assumptions=["Sin cambio de fase ni pérdidas térmicas al entorno."],
            )
            return _make_plan(subject="physics", level=level, comp=comp, inputs={
                "m": _datum("Masa", mass[2], mass[3], mass[4]),
                "c_esp": _datum("Calor específico", c_m[2], c_m[3], c_m[4]),
                "dT": _datum("Cambio de temperatura", dt_val, "K", dt_ev),
            })

    return None


def plan_local_general(text: str, subject: str, level: str) -> Plan | None:
    """Attempt to plan a math or physics problem across general STEM branches without OpenRouter."""
    planners = [
        ("math", _plan_ode),
        ("math", _plan_limit),
        ("math", _plan_series_or_extrema),
        ("math", _plan_linear_algebra),
        ("math", _plan_calculus),
        ("math", _plan_stats_prob_geom),
        ("physics", _plan_physics_general),
        ("math", _plan_system_or_equation),
    ]
    for domain, fn in planners:
        if subject not in ("auto", domain):
            continue
        plan = fn(text, level)
        if plan is not None:
            return plan
    return None
