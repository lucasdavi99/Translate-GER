import struct
import json
import os
from constants import (
    MAGIC, OFFSET_NAME, OFFSET_DATA_BLOCK_BASE, OFFSET_DATA_BLOCK_SIZE,
    OFFSET_STRING_COUNT, OFFSET_ENCODING, NAME_SIZE, ENCODING_SIZE,
    POINTER_TABLE_SCAN_START, POINTER_TABLE_SCAN_END, DEFAULT_ENCODING,
)


def _find_pointer_table(data: bytes, string_count: int, data_size: int) -> int:
    """
    Locate the start of the pointer table by scanning for the DWORD equal to
    string_count (which immediately precedes the first pointer).

    Returns the absolute file offset of ptr[0].
    Raises ValueError if not found.
    """
    for offset in range(POINTER_TABLE_SCAN_START, POINTER_TABLE_SCAN_END, 4):
        if offset + 4 > len(data):
            break
        if struct.unpack_from('<I', data, offset)[0] != string_count:
            continue
        candidate = offset + 4
        if candidate + (string_count + 1) * 4 > len(data):
            continue
        ptrs = [struct.unpack_from('<I', data, candidate + i * 4)[0] for i in range(string_count + 1)]
        if all(ptrs[i] <= ptrs[i + 1] for i in range(string_count)) and ptrs[string_count] <= data_size:
            return candidate
    raise ValueError(
        f"Pointer table não encontrada para string_count={string_count}. "
        "O arquivo pode ser do tipo dados (não traduzível)."
    )


def parse_tr2(filepath: str) -> dict:
    """Read a .tr2 file and return its parsed structure."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado: {filepath}")

    with open(filepath, 'rb') as f:
        data = f.read()

    if len(data) < 0x60:
        raise ValueError(f"Arquivo muito pequeno: {len(data)} bytes")

    if data[:4] != MAGIC:
        raise ValueError(f"Magic inválido: {data[:4]!r} (esperado {MAGIC!r})")

    name_raw = data[OFFSET_NAME:OFFSET_NAME + NAME_SIZE]
    name = name_raw.split(b'\x00')[0].decode('utf-8', errors='ignore')

    string_count = struct.unpack_from('<I', data, OFFSET_STRING_COUNT)[0]
    if string_count == 0:
        raise ValueError("STRING_COUNT é zero — arquivo sem strings.")
    if string_count > 100_000:
        raise ValueError(f"STRING_COUNT suspeito: {string_count}")

    base = struct.unpack_from('<I', data, OFFSET_DATA_BLOCK_BASE)[0]
    data_size = struct.unpack_from('<I', data, OFFSET_DATA_BLOCK_SIZE)[0]

    if base + data_size > len(data):
        raise ValueError(
            f"Data block ({base:#x} + {data_size:#x} = {base+data_size:#x}) "
            f"ultrapassa tamanho do arquivo ({len(data):#x})"
        )

    encoding_raw = data[OFFSET_ENCODING:OFFSET_ENCODING + ENCODING_SIZE]
    encoding = encoding_raw.split(b'\x00')[0].decode('utf-8', errors='ignore').strip()
    if not encoding:
        encoding = DEFAULT_ENCODING

    ptr_table_offset = _find_pointer_table(data, string_count, data_size)
    pointers = [
        struct.unpack_from('<I', data, ptr_table_offset + i * 4)[0]
        for i in range(string_count + 1)
    ]

    strings = []
    for i in range(string_count):
        abs_start = base + pointers[i]
        # End is start of next entry (pointers[i+1] exists for all i up to sc-1
        # because we read sc+1 pointers).  For the last string pointers[sc]
        # may point to trailing padding, which is fine — the null-strip below
        # handles that correctly.
        abs_end = base + pointers[i + 1]

        if abs_start > len(data) or abs_end > len(data) or abs_end < abs_start:
            raise ValueError(f"String {i}: offset fora dos limites ({abs_start:#x}-{abs_end:#x})")

        string_bytes = data[abs_start:abs_end]
        if string_bytes.endswith(b'\x00'):
            string_bytes = string_bytes[:-1]

        try:
            text = string_bytes.decode(encoding, errors='replace')
        except LookupError:
            text = string_bytes.decode(DEFAULT_ENCODING, errors='replace')
            encoding = DEFAULT_ENCODING

        strings.append({
            'id': i,
            'original': text,
            'translated': '',
            'encoding': encoding,
            'size_original': len(string_bytes),
        })

    return {
        'metadata': {
            'filename': os.path.basename(filepath),
            'name_field': name,
            'string_count': string_count,
            'encoding': encoding,
            'total_size': len(data),
            'data_block_base': base,
            'data_block_size': data_size,
            'pointer_table_offset': ptr_table_offset,
        },
        'strings': strings,
    }


def export_json(filepath: str, output_path: str) -> str:
    """Parse a .tr2 file and write a JSON translation file."""
    parsed = parse_tr2(filepath)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(parsed, f, indent=2, ensure_ascii=False)
    return output_path
