import struct
import json
import os
from constants import (
    MAGIC, HEADER_SIZE, TABLE_NAME_SIZE, COLUMN_INDEX_ENTRY_SIZE,
    COLUMN_HEADER_SIZE, STRING_TYPES, DEFAULT_ENCODING,
)


def _cstr(raw: bytes) -> str:
    return raw.split(b'\x00', 1)[0].decode('utf-8', errors='ignore')


def _pad48(text: str) -> bytes:
    b = text.encode('utf-8')[:TABLE_NAME_SIZE]
    return b + b'\x00' * (TABLE_NAME_SIZE - len(b))


def _decode_one_string(col_bytes: bytes, pos: int, ctype: str, col_id: int):
    """Decode a single null-terminated string starting at `pos`. Returns
    (text, next_pos) where next_pos is just past the terminator."""
    if ctype in ('UTF-16', 'UTF-16LE'):
        end = pos
        while not (col_bytes[end] == 0 and col_bytes[end + 1] == 0):
            end += 2
            if end >= len(col_bytes) - 1:
                raise ValueError(f"Coluna {col_id}: string UTF-16 sem terminador (offset {pos:#x})")
        text = bytes(col_bytes[pos:end]).decode('utf-16-le', errors='replace')
        return text, end + 2
    try:
        end = col_bytes.index(0, pos)
    except ValueError:
        raise ValueError(f"Coluna {col_id}: string sem terminador nulo (offset {pos:#x})")
    text = bytes(col_bytes[pos:end]).decode('ascii' if ctype == 'ASCII' else 'utf-8', errors='replace')
    return text, end + 1


CURSOR_MARKER = '￿'
CURSOR_SCAN_WINDOW = 32  # generous upper bound; every real one seen so far is 11 chars total


def _split_cursor_prefix(text: str) -> tuple:
    """Some array_size>1 slots (seen so far: only sub-index 0 of
    tutorial_text.tr2 rows) start with an opaque marker — U+FFFF, a short run
    of units, U+FFFF again — before the human-readable hint text. The run is
    one UTF-16 unit per slot: the byte offset of each hint page from the start
    of the row, which the game uses to cut the pages. Split it off so
    translators only see/edit the real sentence; the injector rebuilds it from
    the translated page lengths (tr2_injector._rebuild_page_table) and
    re-attaches it. Returns (prefix, rest); prefix is '' when the pattern isn't
    present, so this is a no-op for every string that doesn't start with the
    marker."""
    if not text.startswith(CURSOR_MARKER):
        return '', text
    close = text.find(CURSOR_MARKER, 1, 1 + CURSOR_SCAN_WINDOW)
    if close == -1:
        return '', text
    return text[:close + 1], text[close + 1:]


def _raw_if_lossy(col_bytes: bytes, pos: int, next_pos: int, text: str, ctype: str):
    """The cell's original bytes when `text` cannot reproduce them (some
    tables keep non-UTF-8 data in string columns), else None. The writer copies
    them back instead of writing U+FFFD over them."""
    if ctype in ('UTF-16', 'UTF-16LE'):
        raw, codec = bytes(col_bytes[pos:next_pos - 2]), 'utf-16-le'
    else:
        raw, codec = bytes(col_bytes[pos:next_pos - 1]), 'ascii' if ctype == 'ASCII' else 'utf-8'
    return raw if text.encode(codec, errors='replace') != raw else None


def _has_byte_page_table(col_bytes: bytes, pos: int, ctype: str, slots: int) -> bool:
    """8-bit columns (npc_call_npc.tr2) carry the same page table as
    tutorial_text, but in raw bytes: FF FF, one u16 per slot (byte offset of the
    slot from the start of the row), FF FF. The u16s contain NULs, so it has to
    be skipped before splitting the row into strings."""
    end = pos + 4 + 2 * slots
    return (ctype not in ('UTF-16', 'UTF-16LE') and slots > 1 and end <= len(col_bytes)
            and col_bytes[pos:pos + 2] == b'\xff\xff' and col_bytes[end - 2:end] == b'\xff\xff')


def _decode_column(col_bytes: bytes, ctype: str, array_size: int, cell_count: int, col_id: int):
    """Parse the cells of a string column. The offset table has one entry
    per row (cell_count offsets) regardless of array_size. For array_size<=1
    each offset points to a single null-terminated string (dialogue/captions
    — the common case). For array_size>1 (e.g. the 9 hint variants packed
    into each tutorial_text row) each row's offset instead points to exactly
    array_size null-terminated strings packed back-to-back — not a separate
    offset per variant; an unused variant is just an empty string (two zero
    bytes). Returns a flat list of {'valid': bool, 'text': str, 'prefix': str},
    array_size entries per row, in row-major order. 'prefix' (see
    _split_cursor_prefix) is only ever non-empty for array_size>1 columns —
    single-value columns never showed this pattern, so it's left off there
    to avoid changing anything about the well-tested common case."""
    effective_array = array_size if array_size >= 1 else 1
    offsets = list(struct.unpack_from(f'<{cell_count}i', col_bytes, COLUMN_HEADER_SIZE))
    cells = []
    for off in offsets:
        if off <= 0 or off >= len(col_bytes):
            # IsInVaildOffset in GECV terms — no data stored for this row.
            cells.extend({'valid': False, 'text': '', 'prefix': ''} for _ in range(effective_array))
            continue
        pos = off
        byte_table = _has_byte_page_table(col_bytes, pos, ctype, effective_array)
        if byte_table:
            pos += 4 + 2 * effective_array
        for slot in range(effective_array):
            start = pos
            text, pos = _decode_one_string(col_bytes, pos, ctype, col_id)
            raw = _raw_if_lossy(col_bytes, start, pos, text, ctype)
            if effective_array > 1:
                prefix, text = _split_cursor_prefix(text)
            else:
                prefix = ''
            cells.append({'valid': True, 'text': text, 'prefix': prefix, 'raw': raw,
                          'byte_table': byte_table and slot == 0})
    return cells


def parse_tr2(filepath: str) -> dict:
    """Parse a .tr2 "table" file (GECV format): header + column index table +
    a global row-id counter + one blob per column. Only string columns with
    a single value per cell (the normal case for dialogue/captions) are
    exposed as editable strings; everything else is preserved as an opaque
    blob so round-tripping never touches it."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")

    with open(filepath, 'rb') as f:
        data = f.read()

    if len(data) < HEADER_SIZE:
        raise ValueError(f"Arquivo muito pequeno: {len(data)} bytes")
    if data[:4] != MAGIC:
        raise ValueError(f"Magic inválido: {data[:4]!r} (esperado {MAGIC!r})")

    file_header_magic = bytes(data[4:8])
    table_name_raw = bytes(data[8:8 + TABLE_NAME_SIZE])
    table_name = _cstr(table_name_raw)

    col_info_offset, col_count = struct.unpack_from('<ii', data, 0x38)
    if col_count <= 0 or col_count > 10_000:
        raise ValueError(f"Número de colunas suspeito: {col_count} — arquivo pode não ser traduzível.")
    if col_info_offset + col_count * COLUMN_INDEX_ENTRY_SIZE > len(data):
        raise ValueError("Tabela de colunas ultrapassa o fim do arquivo.")

    columns_index = []
    pos = col_info_offset
    for _ in range(col_count):
        cid, coffset, cmagic, csize, usize = struct.unpack_from('<iiiii', data, pos)
        columns_index.append({'id': cid, 'offset': coffset, 'magic': cmagic, 'csize': csize, 'usize': usize})
        pos += COLUMN_INDEX_ENTRY_SIZE

    # PC format: a global row-id counter sits right after the column index
    # table (count:i32 + count*i32 ids). Every column shares this row count.
    counter_pos = pos
    if counter_pos + 4 > len(data):
        raise ValueError("Contador de linhas ausente/truncado.")
    row_count = struct.unpack_from('<i', data, counter_pos)[0]
    counter_block_size = 4 + row_count * 4
    if counter_pos + counter_block_size > len(data) or row_count < 0 or row_count > 1_000_000:
        # Some structural/non-PC-format files have no row counter at all —
        # same "not translatable" bucket as files with no string columns.
        raise ValueError(
            f"Contador de linhas suspeito ({row_count}) — "
            "arquivo provavelmente estrutural (não traduzível)."
        )
    counter_block = bytes(data[counter_pos: counter_pos + counter_block_size])

    columns = []
    flat_strings = []

    for col in columns_index:
        col_start = col['offset']
        col_end = col_start + col['csize']
        if col_start < 0 or col_end > len(data):
            raise ValueError(f"Coluna id={col['id']}: bytes fora dos limites do arquivo.")
        col_bytes = bytes(data[col_start:col_end])

        if len(col_bytes) < COLUMN_HEADER_SIZE:
            # Too small to be a real column — treat as opaque.
            columns.append({
                'id': col['id'], 'magic': col['magic'], 'editable': False,
                'csize': col['csize'], 'raw_blob': col_bytes,
            })
            continue

        name = _cstr(col_bytes[0:48])
        serial_left = bytes(col_bytes[48:56])
        serial_right_version = bytes(col_bytes[56:64])
        type_raw = bytes(col_bytes[64:112])
        ctype = _cstr(type_raw)
        data_70_73 = bytes(col_bytes[112:116])
        data_74 = bytes(col_bytes[116:117])
        data_75 = bytes(col_bytes[117:118])
        array_size = struct.unpack_from('<h', col_bytes, 118)[0]
        data_78_7b = bytes(col_bytes[120:124])
        cell_count = struct.unpack_from('<i', col_bytes, 124)[0]

        # array_size<=1 means one string per row (dialogue/captions — the
        # common case). array_size>1 means each row's single offset points to
        # that many null-terminated strings packed back-to-back (e.g.
        # tutorial_text.tr2 has 9 hint variants per row) — the offset table
        # itself still has exactly one entry per row either way. Capped at 64
        # as a sanity bound — nothing seen in this game's files gets close,
        # so a column claiming more is more likely a misread numeric/opaque
        # column than real text.
        effective_array = array_size if array_size >= 1 else 1
        slot_count = cell_count * effective_array

        editable = (ctype in STRING_TYPES) and 0 <= array_size <= 64 and 0 <= cell_count <= 1_000_000 \
            and COLUMN_HEADER_SIZE + cell_count * 4 <= len(col_bytes)

        column_entry = {
            'id': col['id'], 'magic': col['magic'], 'name': name,
            'type': ctype, 'array_size': array_size, 'cell_count': cell_count,
            'slot_count': slot_count,
            'editable': editable, 'csize': col['csize'],
            'raw_header': {
                'serial_left': serial_left,
                'serial_right_version': serial_right_version,
                'data_70_73': data_70_73, 'data_74': data_74, 'data_75': data_75,
                'data_78_7b': data_78_7b,
            },
        }

        if not editable:
            column_entry['raw_blob'] = col_bytes
            columns.append(column_entry)
            continue

        cells = _decode_column(col_bytes, ctype, array_size, cell_count, col['id'])
        column_entry['cells'] = cells
        column_entry['original_blob'] = col_bytes

        # Between the offset table and the first string the game keeps a small
        # gap — normally 8 bytes holding last_mark + 4 zeros, but a few tables
        # differ. Rather than infer a rule (and get it wrong on the exceptions),
        # record the original bytes so the writer can reproduce them exactly.
        # Getting this wrong shifts every cell pointer and crashes the game
        # only when that particular table is used.
        tail = COLUMN_HEADER_SIZE + cell_count * 4
        valid_offsets = [c_off for c_off in
                         struct.unpack_from(f'<{cell_count}i', col_bytes, COLUMN_HEADER_SIZE)
                         if 0 < c_off < len(col_bytes)] if cell_count else []
        data_start = min(valid_offsets) if valid_offsets else tail + 8
        column_entry['gap'] = bytes(col_bytes[tail:data_start]) if data_start >= tail else b'\x00' * 8

        columns.append(column_entry)

        for idx, cell in enumerate(cells):
            flat_strings.append({
                'id': len(flat_strings),
                'column_id': col['id'],
                'cell_index': idx,
                'original': cell['text'] if cell['valid'] else '',
                'translated': '',
                'encoding': ctype,
                'size_original': len(cell['text'].encode('utf-8')) if cell['valid'] else 0,
            })

    if not flat_strings:
        raise ValueError(
            "Nenhuma coluna de texto traduzível encontrada — "
            "arquivo provavelmente estrutural (não traduzível)."
        )

    main_encoding = next((c['type'] for c in columns if c.get('editable')), DEFAULT_ENCODING)

    return {
        'metadata': {
            'filename': os.path.basename(filepath),
            'name_field': table_name,
            'string_count': len(flat_strings),
            'encoding': main_encoding,
            'total_size': len(data),
            'column_count': col_count,
            # Kept for backward compatibility with older JSON consumers;
            # the new injector does not use these.
            'data_block_base': None,
            'data_block_size': None,
            'pointer_table_offset': None,
        },
        'strings': flat_strings,
        '_internal': {
            'file_header_magic': file_header_magic,
            'table_name_raw': table_name_raw,
            'col_info_offset': col_info_offset,
            'counter_block': counter_block,
            'columns': columns,
        },
    }


def export_json(filepath: str, output_path: str) -> str:
    """Parse a .tr2 file and write a JSON translation file."""
    parsed = parse_tr2(filepath)
    exportable = {'metadata': parsed['metadata'], 'strings': parsed['strings']}
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(exportable, f, indent=2, ensure_ascii=False)
    return output_path
