import os
import struct
from constants import MAGIC, OFFSET_STRING_COUNT, OFFSET_DATA_BLOCK_BASE, OFFSET_DATA_BLOCK_SIZE
from tr2_parser import _find_pointer_table


def validate_tr2(filepath: str) -> list:
    """
    Perform structural validation of a .tr2 file.
    Returns a list of error/warning messages (empty = file looks valid).
    """
    issues = []

    if not os.path.exists(filepath):
        return [f"Arquivo não encontrado: {filepath}"]

    with open(filepath, 'rb') as f:
        data = f.read()

    if len(data) < 0x60:
        return [f"Arquivo muito pequeno: {len(data)} bytes"]

    if data[:4] != MAGIC:
        issues.append(f"Magic inválido: {data[:4]!r} (esperado {MAGIC!r})")
        return issues

    string_count = struct.unpack_from('<I', data, OFFSET_STRING_COUNT)[0]
    if string_count == 0:
        issues.append("STRING_COUNT é zero")
    elif string_count > 100_000:
        issues.append(f"STRING_COUNT suspeito: {string_count}")

    base = struct.unpack_from('<I', data, OFFSET_DATA_BLOCK_BASE)[0]
    data_size = struct.unpack_from('<I', data, OFFSET_DATA_BLOCK_SIZE)[0]

    if base + data_size > len(data):
        issues.append(
            f"Data block ({base:#x}+{data_size:#x}={base+data_size:#x}) "
            f"ultrapassa EOF ({len(data):#x})"
        )
        return issues

    try:
        ptr_table_offset = _find_pointer_table(data, string_count, data_size)
    except ValueError as e:
        issues.append(str(e))
        return issues

    pointers = [
        struct.unpack_from('<I', data, ptr_table_offset + i * 4)[0]
        for i in range(string_count + 1)
    ]

    for i in range(string_count):
        if pointers[i] > pointers[i + 1]:
            issues.append(
                f"Pointer[{i}] ({pointers[i]:#x}) > Pointer[{i+1}] ({pointers[i+1]:#x})"
            )
        end = base + (pointers[i + 1] if i < string_count - 1 else data_size)
        if end > len(data):
            issues.append(f"String {i}: end offset {end:#x} ultrapassa EOF ({len(data):#x})")

    return issues
