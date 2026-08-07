import struct
import json
import os
from constants import MAGIC, HEADER_SIZE, COLUMN_INDEX_ENTRY_SIZE, COLUMN_HEADER_SIZE
from tr2_parser import parse_tr2, _pad48


def _encode_cell(text: str, ctype: str) -> bytes:
    if ctype in ('UTF-16', 'UTF-16LE'):
        return text.encode('utf-16-le', errors='replace') + b'\x00\x00'
    if ctype == 'ASCII':
        return text.encode('ascii', errors='replace') + b'\x00'
    return text.encode('utf-8', errors='replace') + b'\x00'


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

    offsets_size = col['cell_count'] * 4
    body = bytearray()
    offsets = [None] * col['cell_count']
    cursor = COLUMN_HEADER_SIZE + offsets_size

    for idx, cell in enumerate(col['cells']):
        if not cell['valid']:
            continue  # patched to last_mark below, like GECV's invalid_offset_list
        text = translations.get((col['id'], idx))
        if not text:
            text = cell['text']
        encoded = _encode_cell(text, col['type'])
        offsets[idx] = cursor
        body += encoded
        cursor += len(encoded)

    last_mark = cursor
    offsets = [o if o is not None else last_mark for o in offsets]
    offsets_bytes = b''.join(struct.pack('<i', o) for o in offsets)

    blob = bytearray()
    blob += header
    blob += offsets_bytes
    blob += body
    blob += struct.pack('<i', last_mark)
    blob += b'\x00' * 4  # mandatory zero4 after last_mark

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
        col_start = len(out)
        blob = _build_editable_column(col, translations) if col['editable'] else col['raw_blob']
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
