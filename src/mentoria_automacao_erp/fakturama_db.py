"""Leitura somente-leitura do banco HSQLDB do Fakturama2.

O Fakturama usa HSQLDB 2.x com dois arquivos relevantes em
``<instalacao>/Database``:

- ``Database.script``: imagem do último checkpoint (DDL + dados);
- ``Database.log``: transações cometidas desde o checkpoint (WAL).

Este módulo faz o replay determinístico desses arquivos para responder
**se um produto já existe** (por ``ITEMNUMBER``, ignorando registros com
``DELETED = TRUE``) e, quando possível, reconstruir o conteúdo dos
campos grandes (descrição em CLOB e imagem em BLOB) a partir de
``Database.lobs``.

Layout do ``Database.lobs`` (HSQLDB, validado no banco real): um bloco
por LOB, blocos de 32768 bytes alocados sequencialmente na ordem
crescente de ``LOB_IDS.ID``; ``kind = 30`` é BLOB (bytes em
``bloco * 32768``) e ``kind = 40`` é CLOB UTF-16LE (``size`` em
caracteres, dados em ``bloco * 32768 + 1``).

Política de falha: qualquer erro de leitura, encoding, parsing ou
inconsistência do layout resulta em ``None`` (indeterminado) para o
total ou para o campo afetado. O chamador traduz ``None`` em
``NEEDS_REVIEW``/``FAIL`` — nunca em "não existe" ou "igual", evitando
duplicidades e falsos positivos.

Nada é escrito; os arquivos são abertos somente para leitura.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from .config import FAKTURAMA_DB_DIR

logger = logging.getLogger(__name__)

_PRODUCT_TABLE = "FKT_PRODUCT"
_CATEGORY_TABLE = "FKT_CATEGORY"
_TX_PREFIX = re.compile(r"^/\*C\d+\*/")
_CREATE_TABLE = re.compile(
    r'^CREATE\s+(?:MEMORY|GLOBAL|TEMPORARY)\s+TABLE\s+(?:PUBLIC\.)?"?([A-Z_0-9]+)"?\s*\(',
    re.IGNORECASE,
)
_INSERT = re.compile(
    r'^INSERT\s+INTO\s+(?:PUBLIC\.)?"?([A-Z_0-9]+)"?\s*(\([^)]*\))?\s*VALUES\s*\(',
    re.IGNORECASE,
)
_UPDATE = re.compile(
    r'^UPDATE\s+(?:PUBLIC\.)?"?([A-Z_0-9]+)"?\s+SET\s+',
    re.IGNORECASE,
)
_DELETE = re.compile(
    r'^DELETE\s+FROM\s+(?:PUBLIC\.)?"?([A-Z_0-9]+)"?',
    re.IGNORECASE,
)
_WHERE_ID = re.compile(r'\bWHERE\s+"?ID"?\s*=\s*([0-9]+|\'[^\']*\')', re.IGNORECASE)
_WHERE_LOB_ID = re.compile(r'\bWHERE\s+"?LOB_ID"?\s*=\s*([0-9]+)', re.IGNORECASE)
_WHERE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_SET_KEYWORD = re.compile(r"^\s*SET\s+", re.IGNORECASE)


class ParseError(Exception):
    """Falha ao interpretar o formato dos arquivos do HSQLDB."""


@dataclass(frozen=True)
class ProductRow:
    """Linha de produto reconstruída do banco (somente leitura)."""

    item_number: str | None
    name: str | None
    gtin: str | None
    description: str | None
    cost_price: float | None
    price: float | None
    stock: float | None
    category: str | None
    supplier: str | None
    picture_bytes: int | None
    description_chars: int | None = None
    description_text: str | None = None
    picture_sha256: str | None = None


_HEX_BLOB = re.compile(r"^x'([0-9a-fA-F]*)'$")

LOB_BLOCK_SIZE = 32768
LOB_KIND_BLOB = 30
LOB_KIND_CLOB = 40


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _blob_bytes(raw: str | None) -> bytes | None:
    """Bytes de um literal BLOB do HSQLDB (``x'..'``) ou None."""
    if raw is None:
        return None
    match = _HEX_BLOB.match(raw)
    if match is None:
        return None
    hex_digits = match.group(1)
    if len(hex_digits) % 2 != 0:
        return None
    try:
        return bytes.fromhex(hex_digits)
    except ValueError:
        return None


def _blob_size(raw: str | None) -> int | None:
    """Tamanho em bytes de um literal BLOB do HSQLDB (``x'..'``) ou None."""
    data = _blob_bytes(raw)
    return len(data) if data is not None else None


def _is_true(raw: str | None) -> bool:
    return (raw or "").upper() == "TRUE"


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(f"encoding não reconhecido em {path.name}")


def _iter_statements(text: str):
    """Divide o texto em declarações SQL (fim de linha com profundidade 0).

    Lida com prefixos ``/*C<n>*/``, strings com quebras de linha e
    parênteses aninhados dentro de valores.
    """
    depth = 0
    in_string = False
    started = False
    statement_start = 0
    index = 0
    length = len(text)

    while index < length:
        char = text[index]
        if not started:
            if char.isspace():
                index += 1
                continue
            started = True
            statement_start = index
        if in_string:
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    index += 2
                    continue
                in_string = False
            index += 1
            continue
        if char == "'":
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "\n" and depth == 0:
            statement = text[statement_start:index].strip()
            if statement:
                yield statement
            started = False
            index += 1
            continue
        index += 1

    if started:
        statement = text[statement_start:].strip()
        if statement:
            yield statement


def _strip_prefix(statement: str) -> str:
    return _TX_PREFIX.sub("", statement).strip()


def _split_top_level(inner: str) -> list[str]:
    """Divide ``a, 'b, c', NULL`` em componentes de nível superior."""
    parts: list[str] = []
    depth = 0
    in_string = False
    current: list[str] = []
    index = 0
    while index < len(inner):
        char = inner[index]
        if in_string:
            current.append(char)
            if char == "'":
                if index + 1 < len(inner) and inner[index + 1] == "'":
                    current.append(inner[index + 1])
                    index += 2
                    continue
                in_string = False
            index += 1
            continue
        if char == "'":
            in_string = True
            current.append(char)
        elif char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth = max(0, depth - 1)
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    tail = "".join(current).strip()
    if tail or parts:
        parts.append(tail)
    return parts


def _unescape_hsql(raw: str) -> str:
    """Decodifica escapes de string do HSQLDB (``''``, ``\\uXXXX``, ``\\n``…)."""
    if "'" not in raw and "\\" not in raw:
        return raw
    simple = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
        "'": "'",
        '"': '"',
        "\\": "\\",
    }
    out: list[str] = []
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char == "'" and index + 1 < length and raw[index + 1] == "'":
            out.append("'")
            index += 2
            continue
        if char == "\\" and index + 1 < length:
            nxt = raw[index + 1]
            if nxt == "u" and index + 6 <= length:
                try:
                    out.append(chr(int(raw[index + 2 : index + 6], 16)))
                    index += 6
                    continue
                except ValueError:
                    pass
            if nxt in simple:
                out.append(simple[nxt])
                index += 2
                continue
        out.append(char)
        index += 1
    return "".join(out)


def _parse_value(token: str) -> str | None:
    token = token.strip()
    if not token or token.upper() == "NULL":
        return None
    if token.startswith("'"):
        if not token.endswith("'") or len(token) < 2:
            raise ParseError(f"literal de string inválido: {token[:60]!r}")
        return _unescape_hsql(token[1:-1])
    return token


def _parse_values(statement: str, insert_match: re.Match) -> list[str | None]:
    open_index = statement.index("(", insert_match.end() - 1)
    close_index = statement.rindex(")")
    if close_index <= open_index:
        raise ParseError(f"VALUES malformado: {statement[:80]!r}")
    inner = statement[open_index + 1 : close_index]
    return [_parse_value(part) for part in _split_top_level(inner)]


def _parse_column_list(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    inner = raw.strip().lstrip("(").rstrip(")")
    return [name.strip().strip('"') for name in _split_top_level(inner)]


def _parse_create_columns(statement: str) -> list[str]:
    table_keyword = statement.upper().find("TABLE")
    if table_keyword < 0:
        raise ParseError("CREATE TABLE sem keyword TABLE")
    open_index = statement.index("(", table_keyword)
    depth = 0
    in_string = False
    end = None
    for index in range(open_index, len(statement)):
        char = statement[index]
        if in_string:
            if char == "'":
                in_string = False
            continue
        if char == "'":
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end is None:
        raise ParseError("CREATE TABLE sem fechamento de parênteses")
    body = statement[open_index + 1 : end]
    columns: list[str] = []
    for part in _split_top_level(body):
        stripped = part.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper.startswith(
            ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK")
        ):
            continue
        name = stripped.split()[0].strip('"')
        columns.append(name)
    if not columns:
        raise ParseError("CREATE TABLE sem colunas")
    return columns


def _parse_where_id(clause: str) -> str | None:
    match = _WHERE_ID.search(clause)
    if not match:
        return None
    return _parse_value(match.group(1))


class _ReplayState:
    """Estado do replay: produtos (linhas completas) e categorias."""

    def __init__(self) -> None:
        self.product_columns: list[str] = []
        self.rows: dict[str, tuple[str | None, bool]] = {}
        self.records: dict[str, dict[str, str | None]] = {}
        self.category_columns: list[str] = []
        self.categories: dict[str, dict[str, str | None]] = {}
        self.lob_meta: dict[str, tuple[int, int | None]] = {}


def _apply_update(statement: str, state: _ReplayState) -> None:
    match = _UPDATE.match(statement)
    if not match:
        raise ParseError(f"UPDATE não reconhecido: {statement[:80]!r}")
    set_start = match.end()
    where_match = _WHERE.search(statement, set_start)
    if where_match:
        set_clause = statement[set_start : where_match.start()]
        where_clause = statement[where_match.start() :]
    else:
        set_clause = statement[set_start:]
        where_clause = ""
    row_id = _parse_where_id(where_clause) if where_clause else None
    if row_id is None:
        raise ParseError(f"UPDATE sem WHERE ID reconhecível: {statement[:80]!r}")
    assignments: dict[str, str | None] = {}
    for part in _split_top_level(set_clause):
        if "=" not in part:
            raise ParseError(f"atribuição inválida em UPDATE: {part[:60]!r}")
        name, _, raw = part.partition("=")
        assignments[name.strip().strip('"').upper()] = _parse_value(raw)
    if row_id in state.rows:
        item_number, deleted = state.rows[row_id]
        if "ITEMNUMBER" in assignments:
            item_number = assignments["ITEMNUMBER"]
        if "DELETED" in assignments:
            deleted = _is_true(assignments["DELETED"])
        state.rows[row_id] = (item_number, deleted)
    if row_id in state.records:
        state.records[row_id].update(assignments)
    if row_id in state.categories:
        state.categories[row_id].update(assignments)


def _apply_category_insert(statement: str, insert: re.Match, state: _ReplayState) -> None:
    """Insere categoria; falhas são registradas sem derrubar a leitura."""
    try:
        values = _parse_values(statement, insert)
        names = _parse_column_list(insert.group(2)) or state.category_columns
        if not names or len(values) != len(names):
            logger.warning(
                "INSERT de categoria ignorado (colunas=%s valores=%s)",
                len(names or []),
                len(values),
            )
            return
        record = {
            name.upper(): value for name, value in zip(names, values)
        }
        row_id = record.get("ID")
        if row_id is None:
            logger.warning("INSERT de categoria sem ID ignorado")
            return
        state.categories[row_id] = record
    except ParseError as exc:
        logger.warning("INSERT de categoria ignorado: %s", exc)


def _apply_statement(statement: str, state: _ReplayState) -> list[str]:
    """Aplica uma declaração ao estado do replay (produtos e categorias)."""
    statement = _strip_prefix(statement)
    if not statement:
        return state.product_columns
    upper = statement.upper()
    if upper in {"DISCONNECT", "COMMIT", "CHECKPOINT"}:
        return state.product_columns
    if _SET_KEYWORD.match(statement) or upper.startswith("ALTER "):
        return state.product_columns

    create = _CREATE_TABLE.match(statement)
    if create:
        table = create.group(1).upper()
        if table == _PRODUCT_TABLE:
            state.product_columns = _parse_create_columns(statement)
            return state.product_columns
        if table == _CATEGORY_TABLE:
            state.category_columns = _parse_create_columns(statement)
            return state.product_columns

    if upper.startswith("TRUNCATE"):
        if _PRODUCT_TABLE in upper:
            state.rows.clear()
            state.records.clear()
        if _CATEGORY_TABLE in upper:
            state.categories.clear()
        if "LOB_IDS" in upper:
            state.lob_meta.clear()
        return state.product_columns

    insert = _INSERT.match(statement)
    if insert:
        table = insert.group(1).upper()
        if table == _PRODUCT_TABLE:
            if re.search(r"\bSELECT\b", statement, re.IGNORECASE):
                raise ParseError("INSERT com SELECT não suportado")
            values = _parse_values(statement, insert)
            names = _parse_column_list(insert.group(2)) or state.product_columns
            if not names:
                raise ParseError("FKT_PRODUCT sem colunas conhecidas (sem CREATE)")
            if len(values) != len(names):
                raise ParseError(
                    f"INSERT com {len(values)} valores para {len(names)} colunas"
                )
            record = {
                name.upper(): value for name, value in zip(names, values)
            }
            row_id = record.get("ID")
            if row_id is None:
                raise ParseError("INSERT de produto sem ID")
            state.rows[row_id] = (record.get("ITEMNUMBER"), _is_true(record.get("DELETED")))
            state.records[row_id] = record
            return state.product_columns
        if table == _CATEGORY_TABLE:
            _apply_category_insert(statement, insert, state)
            return state.product_columns
        if table == "LOB_IDS":
            values = _parse_values(statement, insert)
            if len(values) >= 2 and values[0] and values[1]:
                try:
                    size = int(values[1])
                    kind: int | None = None
                    if len(values) >= 4 and values[3] is not None:
                        kind = int(values[3])
                    state.lob_meta[values[0]] = (size, kind)
                except ValueError:
                    logger.debug(
                        "LOB_IDS com valor não numérico: %s", values[:4]
                    )
            return state.product_columns

    update = _UPDATE.match(statement)
    if update:
        table = update.group(1).upper()
        if table == _PRODUCT_TABLE:
            _apply_update(statement, state)
            return state.product_columns
        if table == _CATEGORY_TABLE:
            try:
                _apply_update(statement, state)
            except ParseError as exc:
                logger.warning("UPDATE de categoria ignorado: %s", exc)
            return state.product_columns
        if table == "LOB_IDS":
            state.lob_meta.clear()
            return state.product_columns

    delete = _DELETE.match(statement)
    if delete:
        table = delete.group(1).upper()
        if table == _PRODUCT_TABLE:
            row_id = _parse_where_id(statement)
            if row_id is None:
                if _WHERE.search(statement):
                    raise ParseError(
                        f"DELETE sem WHERE ID reconhecível: {statement[:80]!r}"
                    )
                state.rows.clear()
                state.records.clear()
            else:
                state.rows.pop(row_id, None)
                state.records.pop(row_id, None)
            return state.product_columns
        if table == _CATEGORY_TABLE:
            row_id = _parse_where_id(statement)
            if row_id is None:
                if _WHERE.search(statement):
                    logger.warning("DELETE de categoria ignorado: %s", statement[:80])
                else:
                    state.categories.clear()
            else:
                state.categories.pop(row_id, None)
            return state.product_columns
        if table == "LOB_IDS":
            match = _WHERE_LOB_ID.search(statement)
            if match:
                state.lob_meta.pop(match.group(1), None)
            else:
                state.lob_meta.clear()
            return state.product_columns

    return state.product_columns


def _load_replay(paths: list[Path]) -> _ReplayState:
    state = _ReplayState()
    for path in paths:
        if not path.exists():
            continue
        text = _read_text(path)
        for statement in _iter_statements(text):
            try:
                _apply_statement(statement, state)
            except ParseError:
                if _PRODUCT_TABLE in statement.upper():
                    raise
                logger.debug(
                    "declaração ignorada em %s: %s", path.name, statement[:80]
                )
    return state


def _load_paths(db_dir: Path | None) -> list[Path] | None:
    directory = db_dir or FAKTURAMA_DB_DIR
    paths = [directory / "Database.script", directory / "Database.log"]
    if not any(path.exists() for path in paths):
        logger.warning(
            "arquivos do banco do Fakturama não encontrados em %s", directory
        )
        return None
    return paths


def product_numbers(db_dir: Path | None = None) -> set[str] | None:
    """ITEMNUMBER dos produtos existentes (não deletados) ou ``None``."""
    paths = _load_paths(db_dir)
    if paths is None:
        return None
    try:
        state = _load_replay(paths)
    except Exception as exc:  # noqa: BLE001 - fail-safe: indeterminado
        logger.warning("não foi possível ler o banco do Fakturama: %s", exc)
        return None
    return {
        item.strip()
        for item, deleted in state.rows.values()
        if not deleted and item and item.strip()
    }


def _lob_locations(
    lob_meta: dict[str, tuple[int, int | None]],
) -> tuple[dict[str, tuple[int, int]], int] | None:
    """Calcula ``(offset, bytes)`` de cada LOB e o total de blocos.

    Retorna ``None`` quando os metadados estão incompletos ou fora do
    layout conhecido (fail-safe: nenhum conteúdo é extraído).
    """
    if not lob_meta:
        return ({}, 0)
    try:
        ids = sorted(lob_meta, key=int)
    except ValueError:
        return None
    locations: dict[str, tuple[int, int]] = {}
    block = 0
    for lob_id in ids:
        size, kind = lob_meta[lob_id]
        if size <= 0:
            return None
        if kind == LOB_KIND_BLOB:
            byte_len = size
            header = 0
        elif kind == LOB_KIND_CLOB:
            byte_len = size * 2
            header = 1
        else:
            return None
        blocks = (byte_len + LOB_BLOCK_SIZE - 1) // LOB_BLOCK_SIZE
        locations[lob_id] = (block * LOB_BLOCK_SIZE + header, byte_len)
        block += blocks
    return locations, block


class _LobFile:
    """Acesso fail-safe ao conteúdo de LOBs de ``Database.lobs``."""

    def __init__(
        self, data: bytes | None, locations: dict[str, tuple[int, int]]
    ) -> None:
        self._data = data
        self._locations = locations

    def read(self, lob_id: str) -> bytes | None:
        if self._data is None:
            return None
        location = self._locations.get(lob_id)
        if location is None:
            return None
        offset, length = location
        if offset < 0 or length < 0 or offset + length > len(self._data):
            return None
        return self._data[offset : offset + length]


def _open_lob_file(
    directory: Path, lob_meta: dict[str, tuple[int, int | None]]
) -> _LobFile:
    if not lob_meta:
        return _LobFile(None, {})
    computed = _lob_locations(lob_meta)
    if computed is None:
        logger.warning("metadados de LOB_IDS incompletos; conteúdo indeterminado")
        return _LobFile(None, {})
    locations, total_blocks = computed
    path = directory / "Database.lobs"
    if not path.exists():
        return _LobFile(None, locations)
    try:
        data = path.read_bytes()
    except OSError as exc:
        logger.warning("não foi possível ler %s: %s", path, exc)
        return _LobFile(None, locations)
    if len(data) != total_blocks * LOB_BLOCK_SIZE:
        logger.warning(
            "Database.lobs com tamanho inesperado (%s bytes para %s blocos); "
            "conteúdo indeterminado",
            len(data),
            total_blocks,
        )
        return _LobFile(None, locations)
    return _LobFile(data, locations)


def _clob_text(
    lob_file: _LobFile,
    lob_id: str,
    meta: tuple[int, int | None],
) -> str | None:
    _size, kind = meta
    if kind != LOB_KIND_CLOB:
        return None
    raw = lob_file.read(lob_id)
    if raw is None:
        return None
    try:
        return raw.decode("utf-16-le")
    except UnicodeDecodeError:
        return None


def product_rows(db_dir: Path | None = None) -> dict[str, list[ProductRow]] | None:
    """Mapa ``ITEMNUMBER`` -> lista de :class:`ProductRow` (não deletados).

    A lista preserva todos os registros com o mesmo ``ITEMNUMBER`` —
    duplicidades não são escondidas; o chamador decide o que fazer.
    ``None`` indica leitura indeterminada (mesma política de falha de
    :func:`product_numbers`). Campos ausentes no banco vêm como ``None``;
    conteúdo de LOB indeterminado vem como ``None`` com o tamanho
    reportado em ``description_chars``/``picture_bytes``.
    """
    directory = db_dir or FAKTURAMA_DB_DIR
    paths = _load_paths(directory)
    if paths is None:
        return None
    try:
        state = _load_replay(paths)
    except Exception as exc:  # noqa: BLE001 - fail-safe: indeterminado
        logger.warning("não foi possível ler o banco do Fakturama: %s", exc)
        return None
    lob_file = _open_lob_file(directory, state.lob_meta)
    result: dict[str, list[ProductRow]] = {}
    for row_id, (item, deleted) in state.rows.items():
        if deleted or not item or not item.strip():
            continue
        record = state.records.get(row_id, {})
        category: str | None = None
        raw_category = record.get("FK_CATEGORY")
        if raw_category is not None:
            category_row = state.categories.get(raw_category.strip())
            if category_row is not None and not _is_true(
                category_row.get("DELETED")
            ):
                category = (
                    category_row.get("NAME") or category_row.get("CATEGORYNAME")
                )
        raw_description = record.get("DESCRIPTION")
        description: str | None = None
        description_chars: int | None = None
        description_text: str | None = None
        if raw_description is not None:
            if raw_description.isdigit():
                meta = state.lob_meta.get(raw_description)
                if meta is not None:
                    description_chars = meta[0]
                    description_text = _clob_text(lob_file, raw_description, meta)
            else:
                description = raw_description
        raw_picture = record.get("PICTURE")
        picture_bytes: int | None = None
        picture_sha256: str | None = None
        if raw_picture is not None:
            if raw_picture.isdigit():
                meta = state.lob_meta.get(raw_picture)
                if meta is not None:
                    picture_bytes = meta[0]
                    if meta[1] == LOB_KIND_BLOB:
                        data = lob_file.read(raw_picture)
                        if data is not None:
                            picture_sha256 = hashlib.sha256(data).hexdigest()
            else:
                data = _blob_bytes(raw_picture)
                if data is not None:
                    picture_bytes = len(data)
                    picture_sha256 = hashlib.sha256(data).hexdigest()
        row = ProductRow(
            item_number=item.strip(),
            name=record.get("NAME"),
            gtin=record.get("GTIN"),
            description=description,
            description_chars=description_chars,
            description_text=description_text,
            cost_price=_to_float(record.get("COSTPRICE")),
            price=_to_float(record.get("PRICE1")),
            stock=_to_float(record.get("QUANTITY")),
            category=category,
            supplier=record.get("SUPPLIERITEMNUMBER"),
            picture_bytes=picture_bytes,
            picture_sha256=picture_sha256,
        )
        result.setdefault(item.strip(), []).append(row)
    return result
