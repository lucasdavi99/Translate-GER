import struct
import json
import os
from constants import MAGIC, COLUMN_INDEX_ENTRY_SIZE, COLUMN_HEADER_SIZE
from tr2_parser import parse_tr2, _pad48


def _encode_cell(text: str, ctype: str) -> bytes:
    if ctype in ('UTF-16', 'UTF-16LE'):
        return text.encode('utf-16-le', errors='replace') + b'\x00\x00'
    if ctype == 'ASCII':
        # ASCII columns hold identifiers (NP_001, AREA0), not prose. Accented
        # text silently becomes '?' here, so callers should have filtered it
        # out; encoding_issues() reports it before anything is written.
        return text.encode('ascii', errors='replace') + b'\x00'
    return text.encode('utf-8', errors='replace') + b'\x00'


PAGE_TABLE_MARK = 0xFFFF


def _rebuild_page_table(prefix: str, texts: list, ctype: str) -> str:
    """tutorial_text rows open with U+FFFF, one UTF-16 unit per slot, U+FFFF:
    the byte offset of each slot (hint page) from the start of the row. The
    game cuts each page at these offsets rather than at the terminator, so a
    copy kept verbatim slices translated hints at the English lengths
    ("...a troca mai" / "conveniente." on the next page). Verified against
    every row of tutorial_text and tutorial_text_PS4. Any other prefix shape
    is returned unchanged."""
    units = [ord(ch) for ch in prefix]
    if (ctype not in ('UTF-16', 'UTF-16LE') or len(units) != len(texts) + 2
            or units[0] != PAGE_TABLE_MARK or units[-1] != PAGE_TABLE_MARK):
        return prefix
    pos = len(units) * 2
    table = []
    for text in texts:
        if pos >= 0xD800:  # would land in the surrogate range / overflow a unit
            raise ValueError(f"Linha de dica grande demais para a tabela de páginas ({pos} bytes)")
        table.append(pos)
        pos += len(_encode_cell(text, ctype))
    return chr(PAGE_TABLE_MARK) + ''.join(chr(u) for u in table) + chr(PAGE_TABLE_MARK)


def _byte_page_table(chunks: list) -> bytes:
    """FF FF, byte offset of each slot from the start of the row, FF FF
    (see tr2_parser._has_byte_page_table)."""
    pos = 4 + 2 * len(chunks)
    table = []
    for chunk in chunks:
        if pos > 0xFFFF:
            raise ValueError(f"Linha grande demais para a tabela de páginas ({pos} bytes)")
        table.append(pos)
        pos += len(chunk)
    return b'\xff\xff' + struct.pack(f'<{len(table)}H', *table) + b'\xff\xff'


def encoding_issues(json_path: str, original_tr2_path: str) -> list:
    """Translations that the target column cannot represent.

    An ASCII column turns 'ção' into '???' without raising, so the damage only
    shows up in-game as mangled text. Report it up front instead.
    """
    with open(json_path, 'r', encoding='utf-8') as f:
        json_data = json.load(f)

    parsed = parse_tr2(original_tr2_path)
    types = {c['id']: c.get('type') for c in parsed['_internal']['columns']}

    problems = []
    for entry in json_data.get('strings', []):
        text = entry.get('translated') or ''
        if not text:
            continue
        ctype = types.get(entry.get('column_id'))
        if ctype != 'ASCII':
            continue
        try:
            text.encode('ascii')
        except UnicodeEncodeError:
            problems.append(
                f"string #{entry.get('id')} (coluna {entry.get('column_id')}, ASCII): "
                f"{text[:40]!r} tem caracteres fora do ASCII e viraria '?' — "
                f"essa coluna guarda identificadores, não texto de tela."
            )
    return problems


def _build_editable_column(col: dict, translations: dict) -> bytes:
    """Rebuild one editable (string, array_size<=1) column blob: 0x80-byte
    header, a cell_count-sized offset table, the string data, a trailing
    last_mark + 4 zero bytes, then padding out to a 16-byte boundary — this
    mirrors GECV's TR2Writer.BuildBin() exactly, which is what the game's
    own loader validates against."""
    rh = col['raw_header']
    header = bytearray(COLUMN_HEADER_SIZE)
    header[0:48] = _pad48(col['name'])
    header[48:56] = rh['serial_left']
    header[56:64] = rh['serial_right_version']
    header[64:112] = _pad48(col['type'])
    header[112:116] = rh['data_70_73']
    header[116:117] = rh['data_74']
    header[117:118] = rh['data_75']
    struct.pack_into('<h', header, 118, col['array_size'])
    header[120:124] = rh['data_78_7b']
    struct.pack_into('<i', header, 124, col['cell_count'])

    # The offset table has exactly one entry per row (cell_count), no matter
    # array_size — for array_size>1 each row's single offset points to
    # array_size null-terminated strings packed back-to-back, not to a
    # separate offset per variant. col['cells'] is the flat, row-major
    # decode of that (array_size entries per row; 1 when array_size<=1).
    effective_array = col['array_size'] if col['array_size'] >= 1 else 1
    offsets_size = col['cell_count'] * 4
    body = bytearray()
    offsets = [None] * col['cell_count']

    # The gap between the offset table and the first string (captured verbatim
    # by the parser — usually 8 bytes of last_mark + zeros) has to be preserved:
    # cell offsets are absolute within the column, so dropping it shifts every
    # pointer and the game reads garbage. The file still validates and keeps a
    # plausible size, so this only shows up as a crash in whichever scene uses
    # the table.
    gap_template = col.get('gap') or b''
    # Every real table in the game keeps at least these 8 bytes (last_mark +
    # 4 zeros). A file that lacks them was produced by an earlier, buggy
    # writer: it is internally consistent — it even round-trips byte for byte —
    # but the game reads last_mark from this fixed position and gets string
    # bytes instead, then crashes in whichever scene loads the table. Restore
    # the gap so such a file is repaired on the next write.
    if len(gap_template) < 8:
        gap_template = b'\x00' * 8
    cursor = COLUMN_HEADER_SIZE + offsets_size + len(gap_template)

    cells = col['cells']
    for row in range(col['cell_count']):
        base = row * effective_array
        if not cells[base]['valid']:
            continue  # whole row absent, like GECV's invalid_offset_list
        offsets[row] = cursor
        done = [translations.get((col['id'], base + a)) for a in range(effective_array)]
        texts = [t or cells[base + a]['text'] for a, t in enumerate(done)]
        # The marker stripped at parse time (see _split_cursor_prefix) isn't
        # something a translator edits, so it's glued back onto slot 0 here —
        # but rebuilt, not copied, when it is a page table.
        prefix = _rebuild_page_table(cells[base].get('prefix', ''), texts, col['type'])
        chunks = []
        for a, text in enumerate(texts):
            raw = cells[base + a].get('raw')
            if raw is not None and not done[a]:
                # untouched cell the decoded text cannot reproduce
                chunks.append(raw + (b'\x00\x00' if col['type'] in ('UTF-16', 'UTF-16LE') else b'\x00'))
            else:
                chunks.append(_encode_cell((prefix if a == 0 else '') + text, col['type']))
        if cells[base].get('byte_table'):
            chunks[0] = _byte_page_table(chunks) + chunks[0]
        for encoded in chunks:
            body += encoded
            cursor += len(encoded)

    last_mark = cursor
    offsets = [o if o is not None else last_mark for o in offsets]
    offsets_bytes = b''.join(struct.pack('<i', o) for o in offsets)

    # last_mark lives inside that gap, not after the strings — the game's own
    # files never carry it at the end of the block. Reuse the original bytes
    # and refresh only the mark, which moves when the text length changes.
    gap = bytearray(gap_template)
    if len(gap) >= 4:
        struct.pack_into('<i', gap, 0, last_mark)

    blob = bytearray()
    blob += header
    blob += offsets_bytes
    blob += gap
    blob += body

    pad = (-len(blob)) % 16
    blob += b'\x00' * pad

    if len(blob) % 16 != 0:
        raise ValueError(f"Coluna {col['id']}: bloco final não alinhado a 16 bytes.")

    return bytes(blob)


def inject_tr2(json_path: str, original_tr2_path: str, output_path: str) -> str:
    """Rebuild a .tr2 with translated strings from json_path, following the
    real GECV table/column format (see constants.py / tr2_parser.py). Only
    string columns get rewritten; everything else is copied verbatim from
    the original so nothing outside the translated text ever changes."""
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"JSON não encontrado: {json_path}")
    if not os.path.exists(original_tr2_path):
        raise FileNotFoundError(f"Arquivo .tr2 original não encontrado: {original_tr2_path}")

    with open(json_path, 'r', encoding='utf-8') as f:
        try:
            json_data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON mal formatado: {e}")

    if 'strings' not in json_data:
        raise ValueError("JSON inválido: falta campo 'strings'")

    with open(original_tr2_path, 'rb') as f:
        raw = f.read()
    if raw[:4] != MAGIC:
        raise ValueError(f"Arquivo original não é .tr2 válido: magic={raw[:4]!r}")

    parsed = parse_tr2(original_tr2_path)
    internal = parsed['_internal']
    columns = internal['columns']
    editable_columns = [c for c in columns if c['editable']]

    # Map (column_id, cell_index) -> translated text. The JSON exported by
    # this tool already carries column_id/cell_index per entry; fall back to
    # positional mapping (assumes a single editable column) for older JSON.
    translations = {}
    has_column_refs = any('column_id' in e and 'cell_index' in e for e in json_data['strings'])
    if has_column_refs:
        for entry in json_data['strings']:
            if 'column_id' not in entry or 'cell_index' not in entry:
                continue
            text = entry.get('translated') or ''
            if text:
                translations[(entry['column_id'], entry['cell_index'])] = text
    elif len(editable_columns) == 1:
        col_id = editable_columns[0]['id']
        for entry in json_data['strings']:
            text = entry.get('translated') or ''
            if text:
                translations[(col_id, entry['id'])] = text
    elif json_data['strings']:
        raise ValueError(
            "JSON não indica a qual coluna cada string pertence "
            "(campos 'column_id'/'cell_index' ausentes) e o arquivo tem "
            "mais de uma coluna editável — não é possível mapear as traduções."
        )

    out = bytearray()
    out += raw[0:4]
    out += internal['file_header_magic']
    out += internal['table_name_raw']
    out += struct.pack('<ii', internal['col_info_offset'], len(columns))

    if len(out) < internal['col_info_offset']:
        out += b'\x00' * (internal['col_info_offset'] - len(out))

    index_table_pos = len(out)
    out += b'\x00' * (len(columns) * COLUMN_INDEX_ENTRY_SIZE)
    out += internal['counter_block']

    index_entries = []
    for col in columns:
        # Column blocks start on a 16-byte boundary. The row-id counter block
        # that precedes them is 4 + rows*4 bytes, so for many tables it ends
        # mid-boundary (e.g. 0x78) and the game's file pads up to 0x80. Packing
        # the column straight after the counter shifts the whole block, and
        # since every cell offset is absolute the table reads as garbage —
        # a crash confined to whichever scene loads it.
        out += b'\x00' * ((-len(out)) % 16)
        col_start = len(out)
        if not col['editable']:
            blob = col['raw_blob']
        elif len(col.get('gap') or b'') >= 8 and not any(k[0] == col['id'] for k in translations):
            blob = col['original_blob']     # nothing to change: copy it verbatim
        else:
            blob = _build_editable_column(col, translations)
        out += blob
        index_entries.append((col['id'], col_start, col['magic'], len(blob)))

    for i, (cid, coffset, cmagic, csize) in enumerate(index_entries):
        struct.pack_into(
            '<iiiii', out, index_table_pos + i * COLUMN_INDEX_ENTRY_SIZE,
            cid, coffset, cmagic, csize, csize,
        )

    with open(output_path, 'wb') as f:
        f.write(out)

    return output_path


def validate_injection(json_path: str, injected_tr2_path: str) -> list:
    """Re-extract strings from the injected file and compare with JSON."""
    with open(json_path, 'r', encoding='utf-8') as f:
        json_data = json.load(f)

    re_extracted = parse_tr2(injected_tr2_path)
    errors = []

    if re_extracted['metadata']['string_count'] != len(json_data['strings']):
        errors.append(
            f"Contagem de strings divergente: "
            f"esperado {len(json_data['strings'])}, "
            f"obtido {re_extracted['metadata']['string_count']}"
        )
        return errors

    reextracted_by_key = {
        (s['column_id'], s['cell_index']): s['original']
        for s in re_extracted['strings']
    }

    for entry in json_data['strings']:
        key = (entry.get('column_id'), entry.get('cell_index'))
        expected = entry.get('translated') or entry.get('original', '')
        actual = reextracted_by_key.get(key)
        if actual is None:
            errors.append(f"String {key} não encontrada no arquivo reinjetado")
            continue
        if expected != actual:
            errors.append(
                f"String {key} divergente:\n"
                f"  esperado: {expected!r}\n"
                f"  obtido:   {actual!r}"
            )

    return errors
