"""Lectura tolerante de archivos CSV y Excel (.xlsx), con las columnas en cualquier orden.

Acepta UTF-8, UTF-16 y Windows-1252; separadores coma, punto y coma, tabulador o barra;
con o sin encabezado (las columnas se reconocen por su nombre); y precios como 1234.5, $1,234.50 o 1.234,50.
"""
import csv
import io
import re
import unicodedata
import zipfile
from decimal import Decimal

from openpyxl import load_workbook

MAX_ROWS = 20000
MAX_COLUMNS = 80
SKU_HEADERS = {"clave", "codigo", "sku", "cve", "cod", "clave articulo", "clave producto", "codigo articulo",
               "codigo producto", "clave del articulo", "codigo del articulo", "codigo interno"}
QTY_HEADERS = {"cantidad", "cant", "cant.", "piezas", "pzas", "unidades", "pedido"}
COST_HEADERS = {"costo", "costo unitario", "ultimo costo", "costo compra", "precio costo", "precio de costo",
                "precio compra", "precio de compra"}
NAME_HEADERS = {"articulo", "descripcion", "nombre", "producto", "nombre articulo", "nombre del articulo",
                "nombre producto", "nombre del producto", "descripcion articulo", "descripcion del articulo"}
FIELD_HEADERS = {
    **{h: "sku" for h in SKU_HEADERS}, **{h: "name" for h in NAME_HEADERS}, **{h: "cost" for h in COST_HEADERS},
    "familia": "family", "subfamilia": "subfamily", "sub familia": "subfamily", "sub-familia": "subfamily",
    "categoria": "category1", "categoria 1": "category1", "categoria1": "category1",
    "categoria 2": "category2", "categoria2": "category2", "subcategoria": "category2",
    "tipo": "kind", "tipo de producto": "kind", "tipo de articulo": "kind",
    "unidad": "unit", "unidad de venta": "unit", "um": "unit",
}
PRICE_HEADER = re.compile(r"(?:precio|price|lista|pv|pvp|p)?[ ._#-]*(?:de |lista |venta |no\.? ?)*(\d{1,2})?")
# Columnas numéricas que no son precios aunque no se reconozca su nombre.
NOT_PRICES = re.compile(r"existencia|stock|inventario|iva|ieps|impuesto|minimo|maximo|peso|barra|ean|upc|sat\b|"
                        r"descuento|margen|utilidad|volumen|cantidad|pieza|fecha|\bid\b|^no\.?$|^num|telefono|factor")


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


def read_xlsx(data: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > 150 * 1024 * 1024:
                raise CsvError("El archivo de Excel es demasiado grande. Divídelo en partes.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except CsvError:
        raise
    except Exception:
        raise CsvError("No se pudo abrir el archivo de Excel. Guárdalo de nuevo como .xlsx o CSV.")
    for sheet in book.worksheets:  # la primera hoja con datos
        rows = []
        for line, values in enumerate(sheet.iter_rows(values_only=True, max_col=MAX_COLUMNS), start=1):
            cells = [cell_text(v) for v in values]
            if any(cells):
                rows.append((line, cells))
            if len(rows) > MAX_ROWS + 1:
                raise CsvError(f"El archivo tiene más de {MAX_ROWS:,} renglones. Divídelo en partes.")
        if rows:
            width = max(i + 1 for _, cells in rows for i, c in enumerate(cells) if c)
            return [(line, (cells + [""] * width)[:width]) for line, cells in rows]
    raise CsvError("El archivo está vacío.")


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):  # 125.0 -> "125"; nunca en notación científica
        return f"{Decimal(repr(round(value, 8))).normalize():f}"
    return str(value).replace("\x00", "").strip()


def read_rows(data: bytes):
    """Lista de (número de línea, celdas) de un CSV o un .xlsx."""
    if data[:4] == b"PK\x03\x04":
        return read_xlsx(data)
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise CsvError("Es un Excel antiguo (.xls). Ábrelo y usa Guardar como → .xlsx o CSV.")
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
        # El separador correcto da varias columnas y el mismo número en casi todos los renglones.
        first = len(rows[0][1]) if rows else 0
        score = (sum(1 for _, c in rows[:50] if len(c) == first > 1), sum(len(c) for _, c in rows[:50]))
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


def has_header(rows) -> bool:
    head = rows[0][1]
    if any(norm(c) in FIELD_HEADERS or norm(c) in QTY_HEADERS for c in head):
        return True
    if any(_try_number(c) is not None for c in head):
        return False
    return len(rows) > 1 and any(_try_number(c) is not None for c in rows[1][1][1:])


def detect_columns(rows, max_prices: int):
    """Reconoce qué trae cada columna: por su nombre y, si no se conoce, por su contenido.
    -> [{index, header, field, sample}], con field "" si no se usa."""
    header = has_header(rows)
    head = rows[0][1] if header else [""] * len(rows[0][1])
    body = [cells for _, cells in rows[1 if header else 0:][:200]]
    width = max(len(head), max((len(c) for c in body), default=0)) if not header else len(head)
    columns, used = [], set()
    for i in range(width):
        title = head[i] if i < len(head) else ""
        values = [c[i] for c in body if i < len(c) and c[i]]
        numeric = bool(values) and sum(_try_number(v) is not None for v in values) >= len(values) / 2
        key = re.sub(r"[_\s]+", " ", norm(title))
        field = ""
        if header:
            field = FIELD_HEADERS.get(key, "")
            if not field:
                match = PRICE_HEADER.fullmatch(key)
                if match and (key or numeric):
                    number = int(match.group(1) or 0)
                    field = f"price{number}" if 1 <= number <= max_prices else "price"
                elif numeric and not NOT_PRICES.search(key):
                    field = "price"  # p. ej. "Mayoreo"
        else:
            field = ("sku", "name")[i] if i < 2 else "price" if numeric else ""
        columns.append({"index": i, "header": title[:60], "field": field, "sample": (values or [""])[0][:40]})

    # "Artículo" es la clave cuando otra columna trae el nombre y no hay clave.
    names = [c for c in columns if c["field"] == "name"]
    if len(names) > 1:
        if not any(c["field"] == "sku" for c in columns):
            code = next((c for c in names if norm(c["header"]) in ("articulo", "producto")), names[0])
            code["field"] = "sku"
    used = set()
    for c in columns:  # cada dato viene de una sola columna
        if c["field"] and c["field"] != "price":
            if c["field"] in used:
                c["field"] = ""
            used.add(c["field"])
    free = (n for n in range(1, max_prices + 1) if f"price{n}" not in used)
    for c in columns:
        if c["field"] == "price":
            number = next(free, None)
            c["field"] = f"price{number}" if number else ""
    return header, columns


TEXT_LIMITS = {"sku": 60, "name": 250, "family": 120, "subfamily": 120, "category1": 120, "category2": 120,
               "kind": 120, "unit": 20}
FIELD_NAMES = {"sku": "la clave", "name": "el artículo", "family": "la familia", "subfamily": "la subfamilia",
               "category1": "la categoría 1", "category2": "la categoría 2", "kind": "el tipo", "unit": "la unidad"}


def parse_products(data: bytes, max_prices: int, mapping=None):
    """mapping: {índice de columna: campo} para corregir lo detectado.
    -> (columnas, productos [{line, values: {campo: valor}}], errores [{line, error}])."""
    rows = read_rows(data)
    header, columns = detect_columns(rows, max_prices)
    if mapping is not None:
        valid = set(TEXT_LIMITS) | {"cost"} | {f"price{n}" for n in range(1, max_prices + 1)}
        chosen = [mapping.get(str(c["index"]), "") for c in columns]
        filled = [f for f in chosen if f]
        if any(f not in valid for f in filled):
            raise CsvError("Hay una columna con un dato desconocido.")
        if len(set(filled)) != len(filled):
            raise CsvError("Dos columnas no pueden llevar el mismo dato.")
        for c, field in zip(columns, chosen):
            c["field"] = field
    fields = [(c["index"], c["field"]) for c in columns if c["field"]]
    if "sku" not in {f for _, f in fields}:
        return columns, [], []  # falta indicar cuál es la clave
    width, items, errors, seen = len(columns), [], [], {}
    for line, cells in rows[1 if header else 0:]:
        while len(cells) > width and not cells[-1]:
            cells.pop()
        if len(cells) != width:
            errors.append({"line": line, "error": f"tiene {len(cells)} columnas; se esperan {width}"})
            continue
        values, problem = {}, None
        for index, field in fields:
            raw = cells[index]
            if field in TEXT_LIMITS:
                if len(raw) > TEXT_LIMITS[field]:
                    problem = f"{FIELD_NAMES[field]} pasa de {TEXT_LIMITS[field]} caracteres"
                values[field] = raw
            else:
                try:
                    values[field] = parse_number(raw)
                except ValueError as exc:
                    label = "costo" if field == "cost" else f"precio {field[5:]}"
                    problem = f"{label} “{raw[:20]}” {exc}"
            if problem:
                break
        if not problem and not values["sku"]:
            problem = "falta la clave"
        if not problem and "name" in values and not values["name"]:
            problem = "falta el artículo"
        key = values["sku"].upper() if not problem else ""
        if not problem and key in seen:
            problem = f"la clave {values['sku']} está repetida (línea {seen[key]})"
        if problem:
            errors.append({"line": line, "error": problem})
            continue
        seen[key] = line
        items.append({"line": line, "values": values})
    return columns, items, errors


def parse_order(data: bytes):
    """-> (renglones [{line, sku, quantity, cost}], errores). Las claves repetidas se suman y las
    cantidades vacías o en cero se omiten (sirve para subir el catálogo con lo que se quiere)."""
    rows = read_rows(data)
    sku_col, qty_col, cost_col = 0, 1, None
    head = [norm(c) for c in rows[0][1]]
    sku_hits = [i for i, h in enumerate(head) if h in SKU_HEADERS]
    cost_col = next((i for i, h in enumerate(head) if h in COST_HEADERS), None)
    qty_hits = [i for i, h in enumerate(head) if h in QTY_HEADERS]
    if sku_hits or qty_hits:
        if not qty_hits:
            raise CsvError("No encontré la columna “cantidad” en el encabezado.")
        qty_col = qty_hits[0]
        sku_col = sku_hits[0] if sku_hits else head.index("articulo") if "articulo" in head else 0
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
            cost = _try_number(cells[cost_col]) if cost_col is not None and len(cells) > cost_col else None
            lines[key] = {"line": line, "sku": sku, "quantity": quantity, "cost": cost}
    return list(lines.values()), errors
