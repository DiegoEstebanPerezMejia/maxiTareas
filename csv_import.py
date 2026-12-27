"""Lectura tolerante de archivos CSV (Excel en español guarda de varias formas).

Acepta UTF-8, UTF-16 y Windows-1252; separadores coma, punto y coma, tabulador o barra;
con o sin encabezado; y precios como 1234.5, $1,234.50 o 1.234,50.
"""
import csv
import io
import re
import unicodedata
from decimal import Decimal

MAX_ROWS = 20000
SKU_HEADERS = {"clave", "codigo", "sku", "clave articulo", "clave producto"}
QTY_HEADERS = {"cantidad", "cant", "cant.", "piezas", "pzas", "unidades", "pedido"}


class CsvError(ValueError):
    """El archivo completo no se puede leer."""


def norm(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().lower()


def parse_number(raw):
    """Decimal, o None si viene vacío. Lanza ValueError si no es un número válido."""
    text = re.sub(r"[\s\u00a0$]", "", str(raw if raw is not None else ""))
    text = re.sub(r"(?i)^mxn|mxn$", "", text)
    if not text:
        return None
    if not re.fullmatch(r"[\d.,]*\d[\d.,]*", text):
        raise ValueError("no es un número")
    if "," in text and "." in text:  # el último símbolo es el decimal
        thousands = "," if text.rfind(".") > text.rfind(",") else "."
        text = text.replace(thousands, "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+", text):  # 1,234 = mil doscientos treinta y cuatro
        text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    if text.count(".") > 1:
        raise ValueError("no es un número")
    value = Decimal(text if text[0] != "." else "0" + text)
    if value >= Decimal("1e9"):
        raise ValueError("es demasiado grande")
    return value


def decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def read_rows(data: bytes, good_row):
    """Lista de (número de línea, celdas). good_row(celdas) ayuda a reconocer el separador."""
    if data[:4] == b"PK\x03\x04" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise CsvError("Es un archivo de Excel. Ábrelo y usa Guardar como → CSV.")
    text = decode(data).replace("\x00", "")
    first_line, _, rest = text.partition("\n")
    skipped = 0
    if re.fullmatch(r"sep=.\s*", first_line.strip("\r")):
        text, skipped = rest, 1
    best, best_score = None, (-1, 0)
    for delimiter in (";", "\t", "|", ","):
        try:
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
            rows = []
            for cells in reader:
                cells = [c.strip() for c in cells]
                if any(cells):
                    rows.append((reader.line_num + skipped, cells))
                if len(rows) > MAX_ROWS + 1:
                    raise CsvError(f"El archivo tiene más de {MAX_ROWS:,} renglones. Divídelo en partes.")
        except csv.Error:
            continue
        score = (sum(1 for _, cells in rows[:50] if good_row(cells)), sum(len(c) for _, c in rows[:50]))
        if score > best_score:
            best, best_score = rows, score
    if not best:
        raise CsvError("El archivo está vacío.")
    return best


def _try_number(raw):
    try:
        return parse_number(raw)
    except ValueError:
        return None


def parse_products(data: bytes, price_count: int = 8):
    """-> (productos [{line, sku, name, prices}], errores [{line, error}])."""
    width = price_count + 2
    rows = read_rows(data, lambda c: len(c) >= width)
    head = rows[0][1]
    if norm(head[0]) in SKU_HEADERS or (
            any(head[2:]) and all(_try_number(c) is None for c in head[2:])):
        rows = rows[1:]
    items, errors, seen = [], [], {}
    for line, cells in rows:
        while len(cells) > width and not cells[-1]:
            cells.pop()
        if len(cells) != width:
            errors.append({"line": line, "error": f"tiene {len(cells)} columnas; se esperan {width} "
                           f"(clave, artículo y {price_count} precios)"})
            continue
        sku, name = cells[0], cells[1]
        if not sku or not name:
            errors.append({"line": line, "error": "falta la clave o el artículo"})
            continue
        if len(sku) > 60 or len(name) > 250:
            errors.append({"line": line, "error": "la clave (60) o el artículo (250) es demasiado largo"})
            continue
        prices, problem = [], None
        for i, raw in enumerate(cells[2:], start=1):
            try:
                prices.append(parse_number(raw))
            except ValueError as exc:
                problem = f"precio {i} “{raw[:20]}” {exc}"
                break
        if problem:
            errors.append({"line": line, "error": problem})
            continue
        key = sku.upper()
        if key in seen:
            errors.append({"line": line, "error": f"la clave {sku} está repetida (línea {seen[key]})"})
            continue
        seen[key] = line
        items.append({"line": line, "sku": sku, "name": name, "prices": prices})
    return items, errors


def parse_order(data: bytes):
    """-> (renglones [{line, sku, quantity}], errores). Las claves repetidas se suman y las
    cantidades vacías o en cero se omiten (sirve para subir el catálogo con lo que se quiere)."""
    rows = read_rows(data, lambda c: len(c) >= 2 and c[0] and c[1])
    sku_col, qty_col = 0, 1
    head = [norm(c) for c in rows[0][1]]
    sku_hits = [i for i, h in enumerate(head) if h in SKU_HEADERS]
    qty_hits = [i for i, h in enumerate(head) if h in QTY_HEADERS]
    if sku_hits or qty_hits:
        if not qty_hits:
            raise CsvError("No encontré la columna “cantidad” en el encabezado.")
        qty_col = qty_hits[0]
        sku_col = sku_hits[0] if sku_hits else 0
        rows = rows[1:]
    lines, errors = {}, []
    for line, cells in rows:
        sku = cells[sku_col] if len(cells) > sku_col else ""
        raw = cells[qty_col] if len(cells) > qty_col else ""
        try:
            quantity = parse_number(raw)
        except ValueError as exc:
            errors.append({"line": line, "error": f"cantidad “{raw[:20]}” {exc}"})
            continue
        if not quantity:
            continue
        if not sku:
            errors.append({"line": line, "error": "falta la clave"})
            continue
        key = sku.upper()
        if key in lines:
            lines[key]["quantity"] += quantity
        else:
            lines[key] = {"line": line, "sku": sku, "quantity": quantity}
    return list(lines.values()), errors
