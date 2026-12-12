"""Small exact algebra on Q[x]. User text is never passed to eval or a CAS parser."""
import ast
import re
from fractions import Fraction as F

from backend.services.openrouter import InterpretationError
from .contracts import Datum, Solution, Tool, check, step


def polynomial(coeff):
    out = ""
    for power, c in reversed(sorted(coeff.items())):
        if not c:
            continue
        factor = "" if power and abs(c) == 1 else str(abs(c))
        term = factor + ("x" if power == 1 else f"x^{power}" if power else "")
        out += (" - " if c < 0 else " + ") + term
    return ("-" + out[3:] if out.startswith(" - ") else out.removeprefix(" + ")) or "0"


def parse(text):
    text = text.replace("−", "-").replace("·", "*").replace("×", "*").replace("÷", "/")
    text = text.replace(",", ".").replace("²", "^2").replace("³", "^3").replace("^", "**")
    text = re.sub(r"(?<=[0-9)])\s*(?=x|\()", "*", text)
    text = re.sub(r"x\s*(?=\()", "x*", text).strip()
    if not re.fullmatch(r"[0-9x .()+*/-]{1,160}", text) or re.search(r"\d{13}|//|\*{3}", text):
        raise InterpretationError("Usa números, paréntesis y operaciones con x. No admito funciones ni código.")
    try:
        root = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        raise InterpretationError("Revisa la expresión matemática y sus paréntesis.") from None
    if len(list(ast.walk(root))) > 72:
        raise InterpretationError("Divide la expresión en operaciones más cortas.")
    return text, root


def combine(left, right, op):
    if op in ("+", "-"):
        sign = 1 if op == "+" else -1
        result = {k: left.get(k, 0) + sign * right.get(k, 0) for k in left.keys() | right.keys()}
    elif op == "*":
        result = {}
        for a, x in left.items():
            for b, y in right.items():
                result[a+b] = result.get(a+b, 0) + x*y
    elif op == "/":
        if set(right) != {0} or not right[0]:
            raise InterpretationError("Solo se admite dividir entre constantes distintas de cero.")
        result = {k: x/right[0] for k, x in left.items()}
    else:
        if set(right) != {0} or right[0].denominator != 1 or not 0 <= right[0] <= 10:
            raise InterpretationError("El exponente debe ser un entero entre cero y diez.")
        if not right[0] and left == {0: 0}:
            raise InterpretationError("Cero elevado a cero requiere una convención explícita.")
        result = {0: F(1)}
        for _ in range(int(right[0])):
            result = combine(result, left, "*")
    if max(result) > 12 or any(abs(c.numerator) > 10**24 or c.denominator > 10**24 for c in result.values()):
        raise InterpretationError("El grado o los coeficientes exceden el límite del cálculo exacto.")
    return {k: c for k, c in result.items() if c} or {0: F(0)}


OPS = {ast.Add: ("+", "Suma"), ast.Sub: ("-", "Resta"), ast.Mult: ("*", "Producto"),
       ast.Div: ("/", "División"), ast.Pow: ("^", "Potencia")}


def expand(source, node, steps):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        literal = ast.get_source_segment(source, node)
        return {0: F(literal)}
    if isinstance(node, ast.Name) and node.id == "x":
        return {1: F(1)}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return {k: (-v if isinstance(node.op, ast.USub) else v)
                for k, v in expand(source, node.operand, steps).items()}
    if not isinstance(node, ast.BinOp) or type(node.op) not in OPS:
        raise InterpretationError("Esa operación no está en el catálogo matemático.")
    left = expand(source, node.left, steps)
    right = expand(source, node.right, steps)
    op, title = OPS[type(node.op)]
    result = combine(left, right, op)
    steps.append(step(f"op{len(steps)}", title, ast.get_source_segment(source, node).replace("**", "^"),
                      f"({polynomial(left)}) {op} ({polynomial(right)})",
                      "Resuelve esta operación antes de continuar con la expresión exterior.", polynomial(result)))
    return result


def evaluate(source, node, x):
    """Independent scalar evaluation and derivative by the product/chain rules."""
    if isinstance(node, ast.Constant):
        return F(ast.get_source_segment(source, node)), F(0)
    if isinstance(node, ast.Name):
        return x, F(1)
    if isinstance(node, ast.UnaryOp):
        a, da = evaluate(source, node.operand, x)
        return (-a, -da) if isinstance(node.op, ast.USub) else (a, da)
    a, da = evaluate(source, node.left, x)
    b, db = evaluate(source, node.right, x)
    if isinstance(node.op, ast.Add):
        return a+b, da+db
    if isinstance(node.op, ast.Sub):
        return a-b, da-db
    if isinstance(node.op, ast.Mult):
        return a*b, a*db+b*da
    if isinstance(node.op, ast.Div):
        return a/b, (da*b-a*db)/(b*b)
    return (a**int(b), b*a**(int(b)-1)*da) if b else (F(1), F(0))


def quoted_expression(text, evidence):
    """Accept a literal span only if no other mathematical content was left behind."""
    if len(evidence) != 1 or not evidence[0].strip() or text.count(evidence[0]) != 1:
        raise InterpretationError("El modelo debe citar una única expresión completa del enunciado.")
    quote, = evidence
    before, after = text.split(quote)
    outside = before + " " + after
    if (re.search(r"[\d%=+*/^×÷·²³∫√−-]|\bx\b|\b(?:sin|sen|cos|tan|log|ln|raíz|sqrt)\b", outside, re.I)
            or re.search(r"\w$", before)
            or re.match(r"\w", after) or before.rstrip().endswith("(") or after.lstrip().startswith(")")):
        raise InterpretationError("El modelo dejó fuera parte de la expresión. Escribe la operación completa.")
    return quote


def read(tool, text):
    original = text.strip().strip("¿?").rstrip(". ")
    expr = re.sub(r"^(?:por favor,? )?(?:cuánto es|calcula|resuelve|simplifica|evalúa|halla|encuentra|deriva(?!da)|integra(?!l))\b[\s:]*",
                  "", original, flags=re.I)
    expr = re.sub(r"^(?:la |el |una )?(?:ecuación(?: lineal)?|derivada|integral(?: indefinida)?|primitiva|porcentaje)\b(?: de)?[\s:]*",
                  "", expr, flags=re.I)
    expr = re.sub(r"^(?:f\(x\)\s*=\s*|∫\s*)", "", expr, flags=re.I)
    expr = re.sub(r"\s*dx$", "", expr, flags=re.I) if tool.key == "integral" else expr
    if tool.key == "percent":
        expr = re.sub(r"^el\s+", "", expr, flags=re.I)
    return {"expression": Datum(label="Expresión", value=expr.lower(), evidence=expr)}


def solve(tool, inputs):
    expr = inputs["expression"].value
    steps = []
    checks = ["Operaciones permitidas y dominio", "Cálculo con fracciones exactas"]
    if tool.key == "percent":
        match = re.fullmatch(r"(-?\d{1,10}(?:[.,]\d{1,6})?)\s*(?:%|por ciento)\s*(?:de|of)\s*(-?\d{1,10}(?:[.,]\d{1,6})?)", expr)
        if not match:
            raise InterpretationError("Escribe el porcentaje y la base, por ejemplo 15% de 240.")
        rate, base = (F(v.replace(",", ".")) for v in match.groups())
        ratio = rate / 100
        result = ratio * base
        steps = [step("ratio", "Proporción", "p / 100", f"{rate} / 100", "Expresa el porcentaje como fracción de la base.", str(ratio)),
                 step("answer", "Parte", "parte = proporción × base", f"{ratio} × {base}", "Aplica la proporción al total.", str(result))]
        check(result*100 == rate*base)
        checks.append("Producto cruzado de la proporción")
    elif tool.key == "linear":
        if expr.count("=") != 1:
            raise InterpretationError("Escribe una ecuación lineal con una sola igualdad y la incógnita x.")
        left, right = (parse(s) for s in expr.split("="))
        diff = combine(expand(*left, steps), expand(*right, steps), "-")
        if max(diff) > 1:
            raise InterpretationError("La ecuación no es lineal. Esta herramienta resuelve ax + b = cx + d.")
        if not diff.get(1):
            raise InterpretationError("La ecuación no tiene solución." if diff.get(0) else "La igualdad tiene infinitas soluciones.")
        a, b = diff[1], diff.get(0, F(0))
        value = -b/a
        steps += [step("isolate", "Agrupa términos", expr, f"{polynomial(diff)} = 0",
                       "Resta el miembro derecho a ambos lados y pasa la constante al otro miembro.", f"{a}x = {-b}"),
                  step("answer", "Valor de x", "x = −b / a", f"({-b}) / ({a})",
                       "Divide ambos miembros entre el coeficiente de la incógnita.", str(value))]
        check(evaluate(*left, value)[0] == evaluate(*right, value)[0])
        checks.append("Sustitución exacta en ambos lados de la igualdad")
    else:
        source, node = parse(expr)
        coeff = expand(source, node, steps)
        if tool.key == "arithmetic":
            if "x" in expr:
                raise InterpretationError("Falta el valor de x. También puedes pedir la derivada o plantear una igualdad.")
            check(evaluate(source, node, F(0))[0] == coeff[0])
            checks.append("Reevaluación escalar del árbol de operaciones")
            steps.append(step("answer", "Resultado", expr, polynomial(coeff), "Conserva el valor exacto sin redondear.", str(coeff[0])))
        else:
            derivative = tool.key == "derivative"
            output = ({k-1: k*v for k, v in coeff.items() if k} if derivative
                      else {k+1: v/(k+1) for k, v in coeff.items()})
            formula = "d(xⁿ)/dx = n·xⁿ⁻¹" if derivative else "∫ xⁿ dx = xⁿ⁺¹/(n+1) + C"
            result = polynomial(output) + ("" if derivative else " + C")
            steps += [step("terms", "Ordena por grado", expr, polynomial(coeff),
                           "Agrupa los términos de igual potencia.", polynomial(coeff)),
                      step("answer", "Derivada" if derivative else "Familia de primitivas", formula,
                           polynomial(coeff), tool.principle, result)]
            # The difference has degree <= 12. Agreement at 13 distinct points proves identity.
            for x in map(F, range(-6, 7)):
                f, slope = evaluate(source, node, x)
                if derivative:
                    check(sum(c*x**k for k, c in output.items()) == slope)
                else:
                    check(sum(k*c*x**(k-1) for k, c in output.items()) == f)
            checks.append("Identidad polinómica verificada en trece puntos racionales mediante derivación independiente")
    return Solution(steps=steps, answers={"answer": steps[-1].value}, exact=True, checks=checks)


def variant(tool, inputs, n):
    expr = inputs["expression"].value
    if tool.key == "percent":
        base = F(re.split(r"de|of", expr)[-1].strip().replace(",", "."))
        amount = 100 + 20*n
        expr = f"{5*(n+1)}% de {amount + int(base == amount)}"
    elif tool.key == "linear":
        a, b = expr.split("=")
        expr = f"{a} = ({b}) + {n}"
    elif tool.key == "derivative":
        expr = f"({expr}) + {n}x"
    else:
        expr = f"({expr}) + {n}"
    verb = {"arithmetic": "Calcula", "linear": "Resuelve", "derivative": "Deriva",
            "integral": "Integra", "percent": "Calcula"}[tool.key]
    return f"{verb} {expr}.", {"expression": Datum(label="Expresión", value=expr, source="ejercicio")}


def math_tool(key, title, pattern, example, hook, principle, mistake):
    return Tool(key, "math", title, example, pattern, ("answer",), hook, principle, mistake,
                read, solve, variant, assumptions=("Usamos aritmética racional exacta y la variable real x cuando aparece.",))


TOOLS = (
    math_tool("percent", "Porcentajes", r"%|por ciento", "Calcula el 15% de 240.",
              "¿Qué parte del total buscas?", "Convierte el porcentaje en una fracción de cien y multiplícala por la cantidad inicial.",
              "Si calculas un descuento, distingue el ahorro del precio que queda por pagar."),
    math_tool("derivative", "Derivada polinómica", r"\bderiv(?:a|ada)\b", "Deriva 3x^3 - 4x + 7.",
              "¿Cómo cambia la pendiente de esta curva?", "Multiplica cada coeficiente por su exponente y reduce el exponente en una unidad.",
              "Una constante no cambia con la variable, así que su derivada se anula."),
    math_tool("integral", "Integral indefinida", r"\b(?:integra|integral|primitiva)\b|∫", "Integra 3x² + 4x.",
              "¿Qué función tiene esta derivada?", "Aumenta cada exponente en una unidad y divide el coeficiente por el nuevo exponente.",
              "Agrega la constante de integración porque muchas funciones tienen la misma derivada."),
    math_tool("linear", "Ecuación lineal", r"\bx\b.*=|[0-9)]x.*=|=.*x|\becuación\b", "Resuelve 3x + 7 = 22.",
              "¿Qué valor mantiene la igualdad?", "Aplica la misma operación a ambos miembros hasta dejar la incógnita sola.",
              "Sustituye el valor en la igualdad original para detectar cualquier error de signo."),
    math_tool("arithmetic", "Aritmética y fracciones", r"^(?:[¿ ]*(?:calcula|resuelve|simplifica|cuánto es|evalúa)?[: ]*)?[-+(\d.][\d\s.,()+*/^×÷·²³?−-]*$",
              "Calcula 3/4 + 2/5.", "¿Qué operación conviene hacer primero?",
              "Resuelve los paréntesis y potencias antes de los productos, las divisiones y las sumas.",
              "En una suma de fracciones expresa cada parte con el mismo denominador."),
)
