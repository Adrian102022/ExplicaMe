"""Method adapters: trusted symbolic algebra and dimensioned equation models."""
from dataclasses import dataclass
from fractions import Fraction
import math
import re
from statistics import mean, median, pvariance

import sympy as sp

from backend.services.openrouter import InterpretationError
from . import maths, physics
from .contracts import Datum, Solution, Tool, check, display, step

X = sp.Symbol("x", real=True)
EQUATION = r"[-+−\d.x²³^*·×()/ ]+=[-+−\d.x²³^*·×()/ ]+"
INT = re.compile(r"(?:integra(?:l)?(?: definida)?(?: de)?|∫)\s+(.+?)\s+(?:d[xX]\s+)?(?:entre|desde|de)\s+(-?\d+(?:[.,]\d+)?)\s+(?:y|hasta|a)\s+(-?\d+(?:[.,]\d+)?)", re.I)
MATH_ERROR = "Escribe la expresión completa en una sola variable x."


def coefficients(formula):
    source, tree = maths.parse(formula)
    return maths.expand(source, tree, [])


def polynomial(coeff):
    return sum((sp.Rational(v.numerator, v.denominator) * X**k for k, v in coeff.items()), sp.S.Zero)


def math_read(tool, text):
    if tool.key == "symbolic_equation":
        match = re.search(EQUATION, text, re.I)
        if not match or text.count("=") != 1:
            raise InterpretationError(MATH_ERROR)
        # Do not silently drop y from 'y + 3x² = 12' or '3x² = 2y'.
        prefix, suffix = text[:match.start()], text[match.end():]
        if (re.search(r"(?:\b|(?<=\d))[a-z]$",prefix,re.I)
                or re.match(r"[a-z]\b",suffix,re.I) and not match.group().rstrip().endswith(".")):
            raise InterpretationError("Indica los valores de los demás símbolos para despejar la incógnita.")
        requested = re.search(r"\b(?:despeja|halla|calcula|resuelve para|valor de)\s+([a-z])\b(?!\s*[=+*/^−-])",text,re.I)
        if requested and requested.group(1).lower() != "x":
            raise InterpretationError("La incógnita solicitada no aparece en la ecuación en x.")
        expr = match.group().strip().rstrip(".")
    else:
        match = INT.search(text)
        if not match:
            raise InterpretationError("Indica el integrando y ambos límites. Ejemplo Integra x² de 0 a 3.")
        expr = match.group().strip()
    return {"expression": Datum(label="Expresión", value=expr, evidence=expr)}


def equation_data(expr):
    try:
        left, right = (coefficients(s.strip().lower()) for s in expr.split("="))
    except ValueError:
        raise InterpretationError(MATH_ERROR) from None
    coeff = maths.combine(left, right, "-")
    if max(coeff) not in (1, 2, 3, 4):
        raise InterpretationError("Este método admite ecuaciones polinómicas con una incógnita, de grado uno a cuatro.")
    return coeff, polynomial(coeff)


def integral_data(expr):
    match = INT.fullmatch(expr)
    if not match:
        raise InterpretationError(MATH_ERROR)
    function, lo, hi = match.groups()
    coeff = coefficients(re.sub(r"\s+dx$", "", function, flags=re.I).lower())
    a, b = (Fraction(value.replace(",", ".")) for value in (lo, hi))
    if a == b or max(abs(a), abs(b)) > 1000:
        raise InterpretationError("Usa límites distintos, entre menos mil y mil.")
    return coeff, a, b


def real_roots(poly):
    try:
        return sorted(set(sp.Poly(poly, X).real_roots(radicals=True)))
    except (ValueError, NotImplementedError, TypeError):
        raise InterpretationError("No pude aislar de forma fiable las raíces reales de este polinomio.") from None


def math_solve(tool, inputs):
    expr = inputs["expression"].value
    if tool.key == "symbolic_equation":
        coeff, poly = equation_data(expr)
        roots = real_roots(poly)
        degree = max(coeff)
        quadratic = degree == 2
        if any(isinstance(root, sp.CRootOf) for root in roots):
            raise InterpretationError("Este ejemplo requiere raíces algebraicas que el paquete de estudio todavía no presenta.")
        check(all(sp.simplify(poly.subs(X, root)) == 0 for root in roots))
        intervals = sp.Poly(poly, X).intervals()
        check(len(intervals) == len(roots))
        result = "; ".join(str(root) for root in roots) or "Sin raíces reales"
        steps = [step("standard", "Escribe el polinomio", "P(x) = 0", expr,
                      "Resta el miembro derecho al izquierdo.", maths.polynomial(coeff))]
        if quadratic:
            a, b, c = (coeff.get(k, Fraction(0)) for k in (2, 1, 0))
            delta = b*b-4*a*c
            steps.append(step("discriminant", "Discriminante", "Δ = b² − 4ac", f"({b})² − 4·({a})·({c})",
                              "El signo determina cuántas raíces reales hay.", str(delta)))
            check(len(roots) == (2 if delta > 0 else 1 if delta == 0 else 0))
        steps.append(step("answer", "Soluciones reales",
                          "x = (−b ± √Δ) / (2a)" if quadratic else "P(x) = 0",
                          maths.polynomial(coeff) + " = 0",
                          "Sustituye cada raíz en la ecuación y comprueba que ambos lados coinciden.", result))
        checks = ["Sustitución exacta de cada raíz", "Conteo mediante aislamiento de raíces reales"]
        if quadratic:
            checks.append("Número de raíces comprobado mediante el discriminante")
    else:
        coeff, a, b = integral_data(expr)
        poly = polynomial(coeff)
        primitive = sp.integrate(poly, X)
        expected = sum(v * (b**(k+1)-a**(k+1))/(k+1) for k,v in coeff.items())
        value = primitive.subs(X, b) - primitive.subs(X, a)
        check(sp.expand(sp.diff(primitive, X) - poly) == 0 and value == expected)
        result = str(expected)
        steps = [step("primitive", "Primitiva", "F′(x) = f(x)", maths.polynomial(coeff),
                      "Integra por potencias para obtener una primitiva.", str(primitive)),
                 step("answer", "Integral definida", "∫ f(x) dx = F(b) − F(a)", f"F({b}) − F({a})",
                      "Evalúa la primitiva en el extremo superior y resta su valor en el inferior.", result)]
        checks = ["Derivación simbólica de la primitiva", "Cómputo racional independiente por término"]
    return Solution(steps=steps, answers={"answer":result}, checks=checks, exact=True)


def math_variant(tool, inputs, n):
    expr = inputs["expression"].value
    if tool.key == "symbolic_equation":
        coeff, poly = equation_data(expr)
        # Translate the independent variable. This preserves degree and multiplicity.
        # Equations without real roots get distinct practice equations with roots
        # so every exercise can have distinct answer options.
        if not real_roots(poly):
            poly = sp.expand(poly + (X - n) - poly.subs(X, n))
        else:
            poly = sp.expand(poly.subs(X, X-n))
        coeff = {i: Fraction(str(v)) for i, v in enumerate(reversed(sp.Poly(poly,X).all_coeffs()))}
        statement = "Resuelve " + maths.polynomial(coeff) + " = 0"
    else:
        coeff, a, b = integral_data(expr)
        # Pick monotonically spaced integrals of nonnegative increasing powers
        # when a constant or symmetric original would give identical answers.
        if n > 0:
            # Add a constant scaled to the interval width, producing distinct exact integrals.
            coeff[0] = coeff.get(0,0) + Fraction(n)/(b-a)
        statement = f"Integra {maths.polynomial(coeff)} de {decimal_literal(a)} a {decimal_literal(b)}"
    return statement, math_read(tool, statement)


def decimal_literal(value):
    return str(value.numerator) if value.denominator == 1 else format(float(value), ".15g")


physics.QUANTITIES["voltage"] = physics.Quantity("Voltaje", "V", {r"V|voltios?|volts?": 1, "mV": .001, "kV": 1000}, 1e7)
physics.QUANTITIES["molar_mass"] = physics.Quantity("Masa molar", "kg/mol", {"kg/mol": 1, "g/mol": .001}, 1e5)
physics.QUANTITIES["amount"] = physics.Quantity("Cantidad de sustancia", "mol", {"mol|moles": 1}, 1e8)
physics.QUANTITIES["radius"] = physics.Quantity("Radio", "m", {"m|metros?": 1, "cm": .01, "mm": .001}, 1e6)
gravity = physics.QUANTITIES["gravity"]


@dataclass(frozen=True)
class Branch:
    inputs: tuple
    output_unit: str
    equation: str
    calculate: object
    check_result: object


def equal(a,b):
    return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-12)


MODELS = {
    "ohm_relation": {
        "current": Branch(("voltage","resistance"), "A", "I = V / R", lambda v,r:v/r,
                          lambda i,v,r:equal(i*r,v)),
        "voltage": Branch(("current","resistance"), "V", "V = I · R", lambda i,r:i*r,
                          lambda v,i,r:equal(v/r,i)),
        "resistance": Branch(("voltage","current"), "Ω", "R = V / I", lambda v,i:v/i,
                             lambda r,v,i:equal(r*i,v)),
    },
    "fall": {
        "impact_time": Branch(("height","gravity"), "s", "t = √(2h/g)", lambda h,g:math.sqrt(2*h/g),
                              lambda t,h,g:equal(.5*g*t*t,h)),
        "impact_speed": Branch(("height","gravity"), "m/s", "v = √(2gh)", lambda h,g:math.sqrt(2*h*g),
                               lambda v,h,g:equal(v*v/(2*g),h)),
    },
    "moles": {
        "amount": Branch(("mass","molar_mass"),"mol","n = m / M",lambda m,M:m/M,
                         lambda n,m,M:equal(n*M,m)),
        "mass": Branch(("amount","molar_mass"),"kg","m = n · M",lambda n,M:n*M,
                       lambda m,n,M:equal(m/M,n)),
        "molar_mass": Branch(("mass","amount"),"kg/mol","M = m / n",lambda m,n:m/n,
                             lambda M,m,n:equal(M*n,m)),
    },
    "circle": {
        "area": Branch(("radius",),"m²","A = πr²",lambda r:math.pi*r*r,lambda A,r:equal(math.sqrt(A/math.pi),r)),
        "perimeter": Branch(("radius",),"m","C = 2πr",lambda r:2*math.pi*r,lambda C,r:equal(C/(2*math.pi),r)),
    },
}
QUERY = {
    "current": r"corriente|intensidad|amperaje",
    "voltage": r"voltaje|tensión|diferencia de potencial",
    "resistance": r"resistencia",
    "impact_time": r"tiempo|cuánto tarda(?:rá)?|duración",
    "impact_speed": r"rapidez|velocidad",
    "amount": r"moles|cantidad de sustancia",
    "mass": r"\bmasa\b(?!\s+molar)",
    "molar_mass": r"masa molar",
    "area": r"\bárea\b",
    "perimeter": r"perímetro|longitud de (?:la )?circunferencia",
}
LABELS = {"impact_time":"Tiempo de caída","impact_speed":"Rapidez de impacto",
          "area":"Área","perimeter":"Perímetro",
          **{key:physics.QUANTITIES[key].label for key in ("current","voltage","resistance","amount","mass","molar_mass")}}


# Symbols are scoped to a model. In particular, m and M are different.
SYMBOLS = {
    "fall": {"h": "height", "g": "gravity", "t": "impact_time", "v": "impact_speed",
             "vf": "impact_speed", "v_f": "impact_speed", "speed": "impact_speed", "time": "impact_time"},
    "circle": {"r": "radius", "A": "area", "P": "perimeter", "C": "perimeter"},
    "ohm_relation": {"I": "current", "V": "voltage", "R": "resistance"},
    "moles": {"m": "mass", "M": "molar_mass", "n": "amount"},
}


def relation_inputs(key, targets):
    branches = MODELS[key]
    if not targets or len(set(targets)) != len(targets) or any(t not in branches for t in targets):
        raise InterpretationError("La incógnita no pertenece a la ecuación seleccionada.")
    needed = tuple(dict.fromkeys(k for t in targets for k in branches[t].inputs))
    if set(needed).intersection(targets):
        raise InterpretationError("Una sola relación no determina todas esas incógnitas. Indica otro dato independiente.")
    return needed


def relation_targets(key, inputs):
    targets = inputs["target"].value.split(",")
    relation_inputs(key, targets)
    return targets


def output_ids(key, inputs):
    targets = relation_targets(key, inputs)
    return targets if len(targets) > 1 else ["answer"]


def _selector(key, raw):
    name = raw.strip()
    name = SYMBOLS[key].get(name, name.casefold())
    for target in MODELS[key]:
        if name == target or name == LABELS[target].casefold() or re.fullmatch(
            rf"(?:(?:el|la) )?(?:{QUERY[target]})(?: de caída| de impacto| final| al impactar)?", name, re.I
        ):
            return target
    raise InterpretationError("La incógnita no pertenece a la ecuación seleccionada.")


def target_text(tool, text):
    if tool.key == "fall":
        if re.search(r"rozamiento|paracaídas|(?:con|considera) (?:(?:el )?viento|(?:la )?resistencia del aire)|"
                     r"\b(?:no (?:está |parte )?en reposo|sin reposo)|"
                     r"[1-9]\d*(?:[.,]\d+)?\s*(?:m/s|km/h|metros? por segundo)(?![²^/2]| al cuadrado)", text, re.I):
            raise InterpretationError("Este modelo de caída requiere que el objeto parta del reposo sin arrastre.")
        if re.search(r"\b(?:después de|tras|a los|a las)\b.{0,30}\d", text, re.I):
            raise InterpretationError("Este método calcula el instante o la rapidez de impacto.")
    # Independent outputs sharing the same givens can be requested in separate clauses.
    branches = MODELS[tool.key]
    if len({b.inputs for b in branches.values()}) == 1:
        start = re.search(r"¿|\b(?:calcula[r]?|halla[r]?|determina|averigua|obtén|encuentra|cuál|cuánto)\b", text, re.I)
        query = text[start.start():] if start else text
        hits = []
        for target in branches:
            for match in re.finditer(rf"\b(?:{QUERY[target]})\b", query, re.I):
                if not re.match(r"\s+inicial\b", query[match.end():], re.I):
                    hits.append((match.start(),target))
        for symbol,target in SYMBOLS[tool.key].items():
            if target in branches and (match := re.search(rf"\b{symbol}\b(?!\s*=)", query)):
                hits.append((match.start(),target))
        if hits:
            return ",".join(dict.fromkeys(t for _,t in sorted(hits)))
    # Inverse problems distinguish the request from supplied measurements.
    request = re.split(r"\b(?:calcula|calcular|halla|hallar|determina|averigua|obtén|encuentra|cuál es|cuánto)\b",text,flags=re.I)[-1]
    request = re.split(r"(?<!\d)[?.;](?!\d)|\b(?:si|con|para|en|sobre)\b", request)[0]
    if tool.key == "fall" and re.search(r"\bcuánto\s+tard",text,re.I):
        return "impact_time"
    result = [target for target in MODELS[tool.key] if re.search(QUERY[target], request,re.I)]
    if len(result)==1:
        return result[0]
    if tool.key in ("ohm_relation","moles"):
        missing=[k for k in MODELS[tool.key] if physics.quantity(k,text) is None]
        if len(missing)==1 and (not result or len(result)>1):
            return missing[0]
    raise InterpretationError("Indica una sola incógnita de este ejercicio.")


def cited_quantity(key, text, quote):
    """Parse only the original source. A short quote cannot change its sign, scale or unit."""
    datum = physics.quantity(key, text)
    if quote is None:
        return datum
    if not datum or not quote or quote not in text:
        raise InterpretationError(f"No se encontró una medida válida de {physics.QUANTITIES[key].label.lower()}.")
    measurement = datum.evidence
    number = re.match(r"[+−-]?\d+(?:[.,]\d+)?", measurement).group()
    if quote == number:
        hits = re.findall(r"(?<![\w.,+−-])" + re.escape(number) + r"(?!\d|[.,]\d)", text)
        if len(hits) == 1:
            return datum
    elif measurement in quote and not re.search(r"\d", quote.replace(measurement, "", 1)):
        # Reparse to reject partial matches inside another number or unit.
        if physics.quantity(key, quote) == datum:
            return datum
    raise InterpretationError(f"La cita de {datum.label.lower()} es ambigua o no corresponde a su medida y unidad.")


def relation_read(tool, text, selected=None, quotes=None):
    target=target_text(tool,text)
    requested=target.split(",")
    needed=relation_inputs(tool.key, requested)
    if selected is not None and selected.strip() == tool.key and len(requested) < 2:
        raise InterpretationError("El plan identifica un método pero no su incógnita.")
    if selected is not None and selected.strip() != tool.key:
        proposed = [_selector(tool.key, t) for t in re.split(r"[,;/+&]|\s+(?:y|e|and)\s+", selected)]
        if len(set(proposed)) != len(proposed) or set(proposed) != set(requested):
            raise InterpretationError("Las incógnitas elegidas no coinciden con la pregunta.")
    if quotes is not None and not quotes.keys() <= set(needed):
        raise InterpretationError("El plan contiene magnitudes ajenas al método.")
    found={"target": Datum(label="Incógnita",value=target,source="supuesto")}
    for key in needed:
        matching=quotes.get(key) if quotes else None
        value=cited_quantity(key,text,matching)
        if value:
            found[key]=value
    if "gravity" in needed and "gravity" not in found and re.search(r"\bg\s*=\s*[-+−\d]",text,re.I):
        raise InterpretationError("Indica la gravedad con unidades de aceleración.")
    if "gravity" in needed and "gravity" not in found and not re.search(r"\b(luna|marte|moon|mars|planeta|venus|júpiter|saturno)\b",text,re.I):
        found["gravity"]=Datum(label=gravity.label,value=9.8,unit=gravity.unit,source="supuesto")
    return found


def relation_solve(tool, inputs):
    targets = relation_targets(tool.key, inputs)
    steps, answers = [], {}
    for target, output in zip(targets, output_ids(tool.key, inputs), strict=True):
        parts = _solve_branch(tool, inputs, target, output)
        steps.extend(parts)
        answers[output] = parts[-1].value
    checks = ["Unidades y dominio", "Sustitución inversa en la ecuación física"]
    if {"impact_speed", "impact_time"} <= answers.keys():
        check(equal(answers["impact_speed"], inputs["gravity"].value * answers["impact_time"]))
        checks.append("Concordancia entre rapidez y tiempo mediante v = gt")
    return Solution(steps=steps,answers=answers,checks=checks,exact=False)


def _solve_branch(tool, inputs, target, output):
    branch=MODELS[tool.key][target]
    values=[]
    for key in branch.inputs:
        value=inputs[key]
        check(isinstance(value.value,float) and 0<value.value<=physics.QUANTITIES[key].limit and value.unit==physics.QUANTITIES[key].unit)
        values.append(value.value)
    result=branch.calculate(*values)
    check(math.isfinite(result) and branch.check_result(result,*values))
    terms = [display(inputs[k].value,inputs[k].unit) for k in branch.inputs]
    steps = []
    note = "Coloca los datos en la ecuación despejada y comprueba la unidad del resultado."
    if target == "impact_time":
        h,g = values
        squared = 2*h/g
        check(equal(result**2, squared))
        steps.append(step("squared_time", "Despeja el tiempo al cuadrado", "h = gt²/2  →  t² = 2h/g",
                          f"2 × {terms[0]} / ({terms[1]})",
                          "Desde el reposo, el descenso crece con el cuadrado del tiempo. Duplica la altura y divide entre la gravedad.",
                          squared,"s²"))
        substitution = f"√({steps[0].display})"
        note = "Toma la raíz positiva porque medimos el tiempo transcurrido desde que se soltó el objeto."
    elif target == "impact_speed":
        substitution = f"√(2 × {terms[1]} × {terms[0]})"
    elif tool.key == "circle":
        substitution = f"π × ({terms[0]})²" if target == "area" else f"2 × π × {terms[0]}"
    else:
        substitution = (" / " if "/" in branch.equation else " × ").join(terms)
    steps.append(step(output,LABELS[target],branch.equation,substitution,note,result,branch.output_unit))
    return steps


def relation_variant(tool, inputs, n):
    targets=relation_targets(tool.key,inputs)
    varied={"target":inputs["target"]}
    for i,key in enumerate(relation_inputs(tool.key,targets)):
        item=inputs[key]
        factor=1+n/10 if i==0 else 1
        if item.value*factor>physics.QUANTITIES[key].limit:
            factor=1-n/10
        varied[key]=item.model_copy(update={"value":float(f"{item.value*factor:.10g}"),"source":"ejercicio","evidence":None})
    given=" y ".join(f"{d.label.lower()} de {display(d.value,d.unit)}" for k,d in varied.items() if k!="target")
    requested = " y ".join(LABELS[t].lower() for t in targets)
    return f"{tool.title} con {given}. Calcula {requested}.", varied


def probability_read(tool, text):
    matches = {
        "favorable": re.search(r"(?<!\d)(\d{1,7})\s+(?:casos?\s+|resultados?\s+)?favorables?", text, re.I),
        "total": re.search(r"(?<!\d)(\d{1,7})\s+(?:casos?|resultados?|eventos?)\s+(?:posibles|equiprobables|en total)", text,re.I),
    }
    if not all(matches.values()):
        raise InterpretationError("Indica cuántos resultados son favorables y cuántos resultados equiprobables hay en total.")
    if re.search(r"no (?:son |son todos )?equiprobables|no tienen la misma probabilidad|distintas probabilidades",text,re.I):
        raise InterpretationError("Este cálculo requiere resultados equiprobables.")
    return {key: Datum(label=label,value=float(matches[key].group(1)),evidence=matches[key].group())
            for key,label in (("favorable","Casos favorables"),("total","Casos posibles"))}


def probability_solve(tool, inputs):
    wins,total=(int(inputs[name].value) for name in ("favorable","total"))
    check(wins == inputs["favorable"].value and total == inputs["total"].value and 0<=wins<=total and total>0)
    value=Fraction(wins,total)
    check(0<=value<=1 and value+Fraction(total-wins,total)==1)
    result=str(value)
    return Solution(steps=[step("answer","Probabilidad","P(A) = casos favorables / casos posibles",f"{wins} / {total}",
                                "Cuenta resultados elementales equiprobables y simplifica la fracción.",result)],
                    answers={"answer":result},checks=["Dominio de la probabilidad", "Suma con el complemento"],exact=True)


def probability_variant(tool, inputs, n):
    wins,total=(int(inputs[name].value) for name in ("favorable","total"))
    total=max(wins+9,total+7)+n
    text=f"Calcula la probabilidad con {max(1,wins)} casos favorables de {total} resultados equiprobables."
    return text,probability_read(tool,text)


MEASURES = {"media":(mean,"Σxᵢ / n"),"mediana":(median,"Valor central de los datos ordenados"),
            "varianza poblacional":(pvariance,"Σ(xᵢ − μ)² / n")}
STATS_QUERY = r"\b(media|mediana|varianza poblacional)\s+(?:de\s+)?(?:los datos\s*)?[:\[(]?\s*((?:-?\d+(?:\.\d+)?[ ,;]+){1,29}-?\d+(?:\.\d+)?)"


def stats_read(tool, text):
    found=re.search(STATS_QUERY,text,re.I)
    if not found:
        raise InterpretationError("Indica media, mediana o varianza poblacional y escribe los datos separados por espacios.")
    label,raw=found.groups()
    return {"target":Datum(label="Estadístico",value=label.lower(),source="supuesto"),
            "observations":Datum(label="Datos",value=raw.strip(),evidence=raw.strip())}


def stats_solve(tool, inputs):
    label=inputs["target"].value
    values=sorted(Fraction(v) for v in re.split(r"[,;\s]+",inputs["observations"].value))
    check(2<=len(values)<=30 and all(abs(v)<=1e9 for v in values))
    operation,formula=MEASURES[label]
    value=operation(values)
    n=len(values)
    independent=(sum(values)/n if label=="media" else
                 (values[n//2]+values[(n-1)//2])/2 if label=="mediana" else
                 sum(v*v for v in values)/n-(sum(values)/n)**2)
    check(value==independent)
    shown=str(value)
    return Solution(steps=[step("answer",label.capitalize(),formula,", ".join(map(str,values)),
                                "Ordena o suma las observaciones con la regla del estadístico elegido.",shown)],
                    answers={"answer":shown},checks=["Comprobación racional mediante una definición equivalente"],exact=True)


def stats_variant(tool, inputs, n):
    values=list(map(Fraction,re.split(r"[,;\s]+",inputs["observations"].value)))
    label=inputs["target"].value
    if label=="varianza poblacional":
        # Widen the extremes so each variant has a different variance, even
        # when the original data set contains only one repeated value.
        values.sort()
        values[-1]+=n
        values[0]-=n
    else:
        values=[v+n for v in values]
    text="Calcula "+label+" de "+", ".join(decimal_literal(v) for v in values)+"."
    return text,stats_read(tool,text)


def tool(key,subject,title,example,pattern,hook,principle,mistake,read,solve,variant,assumptions=()):
    return Tool(key,subject,title,example,pattern,("answer",),hook,principle,mistake,read,solve,variant,
                assumptions=assumptions)


TOOLS=(
    tool("statistics","math","Estadística descriptiva","Calcula la media de 2, 4, 6, 8.",STATS_QUERY,
         "¿Qué nos cuentan estas observaciones?", "Resume las observaciones con una medida de centro o dispersión.",
         "Comprueba si te piden un centro o una medida de cuánto se apartan los datos de ese centro.",
         stats_read,stats_solve,stats_variant,("Los datos representan observaciones con igual peso.",)),
    tool("laplace","math","Probabilidad con resultados equiprobables",
         "Calcula la probabilidad con 3 casos favorables de 8 resultados equiprobables.",
         r"\bprobabilidad\b.*(?:favorables|equiprobables)", "¿Qué parte de los casos cuenta?",
         "Compara los resultados favorables con todos los resultados posibles de igual probabilidad.",
         "Contar casos solo funciona si cada resultado elemental tiene la misma probabilidad.",
         probability_read,probability_solve,probability_variant,("Los resultados elementales son equiprobables.",)),
    tool("symbolic_equation","math","Ecuación polinómica","Resuelve x² − 5x + 6 = 0.",
         r"(?:cuadrática|polinómica)|x\s*(?:\^2|²|\^3|³|\^4)", "¿Qué valores cumplen la igualdad?",
         "Lleva todos los términos a un lado y busca los valores que anulan el polinomio.",
         "Comprueba las soluciones sustituyéndolas en la igualdad original.",math_read,math_solve,math_variant,
         ("Buscamos soluciones en los números reales.",)),
    tool("definite_integral","math","Integral definida","Integra x² de 0 a 3.", INT.pattern,
         "¿Cómo acumulas esta cantidad variable?", "Una primitiva permite evaluar la acumulación entre los extremos.",
         "Evalúa el extremo superior y resta el inferior, incluso si la función toma valores negativos.",
         math_read,math_solve,math_variant,("La función polinómica es continua en todo el intervalo.",)),
    tool("fall","physics","Caída libre","Un objeto se deja caer desde 120 m. ¿Cuánto tarda en llegar al suelo?",
         r"caída libre|se deja caer|cae desde|caer desde", "¿Cuánto tarda en tocar el suelo?",
         "Desde el reposo, el descenso es proporcional al cuadrado del tiempo.",
         "La masa se cancela en el modelo ideal porque todos los objetos tienen la misma aceleración gravitatoria.",
         relation_read,relation_solve,relation_variant,("Parte del reposo, con gravedad constante y sin resistencia del aire.",)),
    tool("ohm_relation","physics","Relación voltaje, corriente y resistencia",
         "Una resistencia de 6 Ω tiene una diferencia de potencial de 12 V. Calcula la corriente.",
         r"ley de ohm|diferencia de potencial|voltaje|tensión eléctrica", "¿Qué limita el paso de corriente?",
         "La ley de Ohm relaciona voltaje, corriente y resistencia. Despeja la magnitud que buscas.",
         "Verifica que las unidades sean voltios, amperios y ohmios antes de sustituir.",
         relation_read,relation_solve,relation_variant,("Componente óhmico de resistencia constante.",)),
    tool("moles","chemistry","Relación masa, masa molar y moles",
         "Una muestra de 18 g tiene una masa molar de 18 g/mol. Calcula los moles.",
         r"\bmasa molar\b", "¿Cuánta sustancia contiene la muestra?",
         "La masa molar relaciona la masa de una muestra con su cantidad de sustancia.",
         "Usa la misma unidad de masa al escribir la masa y la masa molar.",
         relation_read,relation_solve,relation_variant,("La muestra tiene composición conocida y una sola masa molar.",)),
    tool("circle","math","Área y perímetro del círculo",
         "Un círculo tiene un radio de 4 cm. Calcula el área.",
         r"\b(?:círculo|circunferencia)\b.*\bradio\b|\bradio\b.*\b(?:círculo|circunferencia)\b",
         "¿Cuánto espacio ocupa el círculo?", "El radio determina las medidas de un círculo.",
         "Distingue el área, en unidades cuadradas, de la longitud de la circunferencia.",
         relation_read,relation_solve,relation_variant,("Círculo en geometría euclídea.",)),
)

