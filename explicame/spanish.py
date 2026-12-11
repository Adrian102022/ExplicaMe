"""Números a palabras en español (0–999 y decimales) para que la voz los lea bien."""
_U = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
      "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidós",
      "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve"]
_D = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta", 7: "setenta", 8: "ochenta", 9: "noventa"}
_C = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos", 5: "quinientos", 6: "seiscientos",
      7: "setecientos", 8: "ochocientos", 9: "novecientos"}


def entero(n: int) -> str:
    if n < 0 or n > 999:
        raise ValueError("solo 0–999")
    if n < 30:
        return _U[n]
    if n < 100:
        d, u = divmod(n, 10)
        return _D[d] if u == 0 else f"{_D[d]} y {_U[u]}"
    if n == 100:
        return "cien"
    c, r = divmod(n, 100)
    return _C[c] if r == 0 else f"{_C[c]} {entero(r)}"


def numero(x: float, decimales: int = 1) -> str:
    """15.32 -> «quince coma tres». Los decimales se dicen dígito a dígito."""
    s = f"{x:.{decimales}f}"
    ent, _, dec = s.partition(".")
    out = entero(int(ent))
    if dec and int(dec) != 0:
        out += " coma " + " ".join(_U[int(d)] for d in dec)
    return out
