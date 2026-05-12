import struct
import json
import os
from constants import MAGIC, DEFAULT_ENCODING
from tr2_parser import parse_tr2, _find_pointer_table


def inject_tr2(json_path: str, original_tr2_path: str, output_path: str) -> str:
    """
    Build a new .tr2 with translated strings from json_path.

    Layout preserved:
      [0 – ptr_table_offset)         header + sub-header (verbatim, except data_block_size)
      [ptr_table_offset – ptr_end)    pointer table (recalculated)
      [ptr_end – strings_start)       padding between ptr table and strings (verbatim)
      [strings_start – EOF)           translated strings (replaced)
    """
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"JSON não encontrado: {json_path}")
    if not os.path.exists(original_tr2_path):
        raise FileNotFoundError(f"Arquivo .tr2 original não encontrado: {original_tr2_path}")

    with open(json_path, 'r', encoding='utf-8') as f:
        try:
            json_data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON mal formatado: {e}")

    if 'strings' not in json_data or 'metadata' not in json_data:
        raise ValueError("JSON inválido: faltam campos 'strings' ou 'metadata'")

    with open(original_tr2_path, 'rb') as f:
        original_data = bytearray(f.read())

    if original_data[:4] != MAGIC:
        raise ValueError(f"Arquivo original não é .tr2 válido: magic={bytes(original_data[:4])!r}")

    string_count = len(json_data['strings'])
    if string_count == 0:
        raise ValueError("JSON não contém strings")

    encoding = json_data['metadata'].get('encoding', DEFAULT_ENCODING) or DEFAULT_ENCODING

    base = struct.unpack_from('<I', original_data, 0x44)[0]
    orig_data_size = struct.unpack_from('<I', original_data, 0x4C)[0]

    ptr_table_offset = json_data['metadata'].get('pointer_table_offset')
    if ptr_table_offset is None:
        ptr_table_offset = _find_pointer_table(bytes(original_data), string_count, orig_data_size)

    orig_pointers = [
        struct.unpack_from('<I', original_data, ptr_table_offset + i * 4)[0]
        for i in range(string_count + 1)
    ]
    ptr_table_end = ptr_table_offset + (string_count + 1) * 4

    # ptrs[0] is the relative offset of the first string from base (fixed)
    first_string_relative = orig_pointers[0]
    strings_start_abs = base + first_string_relative

    # Padding between end of pointer table and start of strings (preserve verbatim)
    padding = bytes(original_data[ptr_table_end:strings_start_abs])

    # Build new string data and recalculate pointers
    new_pointers = []
    new_strings_bytes = b''
    cumulative = 0

    for entry in json_data['strings']:
        new_pointers.append(first_string_relative + cumulative)
        text = entry.get('translated') or entry.get('original', '')
        try:
            encoded = text.encode(encoding) + b'\x00'
        except (LookupError, UnicodeEncodeError):
            encoded = text.encode(DEFAULT_ENCODING, errors='replace') + b'\x00'
        new_strings_bytes += encoded
        cumulative += len(encoded)

    # Preserve trailing padding: bytes after the last string in the data block.
    # orig_pointers[sc] points to that padding region (or equals data_size = no padding).
    orig_last_ptr = orig_pointers[string_count]
    trailing_padding = bytes(original_data[base + orig_last_ptr: base + orig_data_size])

    # ptrs[sc] in the new file: same relative position from the new end-of-strings
    new_last_ptr = first_string_relative + cumulative
    new_pointers.append(new_last_ptr)
    new_data_size = new_last_ptr + len(trailing_padding)

    # Serialize pointer table
    pointer_table_bytes = b''.join(struct.pack('<I', p) for p in new_pointers)

    # Update data_block_size fields in header copy
    struct.pack_into('<I', original_data, 0x4C, new_data_size)
    struct.pack_into('<I', original_data, 0x50, new_data_size)  # mirror field

    header_part = bytes(original_data[:ptr_table_offset])
    final_file = header_part + pointer_table_bytes + padding + new_strings_bytes + trailing_padding

    with open(output_path, 'wb') as f:
        f.write(final_file)

    return output_path


def validate_injection(json_path: str, injected_tr2_path: str) -> list:
    """
    Re-extract strings from the injected file and compare with JSON.
    Returns a list of discrepancy messages (empty = all good).
    """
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

    for entry in json_data['strings']:
        i = entry['id']
        expected = entry.get('translated') or entry.get('original', '')
        actual = re_extracted['strings'][i]['original']
        if expected != actual:
            errors.append(
                f"String [{i}] divergente:\n"
                f"  esperado: {expected!r}\n"
                f"  obtido:   {actual!r}"
            )

    return errors
