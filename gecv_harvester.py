"""
Recover the English original text for each fixed address used by
GECV_STR.bin, by reading process memory of a RUNNING, UNMODIFIED (English
data.qpck, no dinput8/CE_DATA proxy installed) GER.exe.

GECV_STR.bin addresses are module-relative slots that hold a pointer to the
currently-loaded string for that line — the same address always corresponds
to the same in-game line, regardless of language. We already know every
address we care about (from the Chinese mod's GECV_STR.bin), so unlike
mem_scan.py (which *searches* memory for a known string), this just reads
the pointer at each known slot directly and dereferences it. Safe: only
PROCESS_VM_READ, never writes to the target process.

Coverage is necessarily partial on any single run — a slot only holds a
valid pointer once the game has loaded that particular line at least once
this session. Run repeatedly while playing/revisiting areas; results merge
into the same checkpoint file, and an address already resolved is never
overwritten with a "not found" result.

Usage:
  python3 gecv_harvester.py <GECV_STR.bin> <checkpoint.json>
"""
import ctypes
import json
import os
import sys

from mem_scan import find_pid, open_process, get_main_module
from gecv_str_parser import parse_gecv_str

MODULE_BASE = 0x400000  # GER.exe loads at a fixed base; no ASLR (confirmed in INVESTIGACAO_TEXTO_RUNTIME.md)
MAX_STRING_LEN = 4096


def read_pointer_string(handle, addr: int, module_base: int, module_size: int, max_len: int = MAX_STRING_LEN):
    """Read the 4-byte pointer stored at `addr`, then read the null-terminated
    UTF-8 string it points to. Returns None if the pointer is null, points
    outside any plausible allocation, or the read fails (line not loaded
    yet in this session)."""
    ptr_buf = ctypes.create_string_buffer(4)
    bytes_read = ctypes.c_size_t(0)
    ok = ctypes.windll.kernel32.ReadProcessMemory(
        handle, ctypes.c_void_p(addr), ptr_buf, 4, ctypes.byref(bytes_read)
    )
    if not ok or bytes_read.value != 4:
        return None

    target = int.from_bytes(ptr_buf.raw, 'little')
    if target == 0:
        return None

    # Read in growing chunks until we find a NUL or hit max_len — cheaper
    # than reading max_len every time, and avoids over-reading into
    # unmapped pages right past a short string.
    chunk = 256
    data = bytearray()
    while len(data) < max_len:
        buf = ctypes.create_string_buffer(chunk)
        got = ctypes.c_size_t(0)
        ok = ctypes.windll.kernel32.ReadProcessMemory(
            handle, ctypes.c_void_p(target + len(data)), buf, chunk, ctypes.byref(got)
        )
        if not ok or got.value == 0:
            return None if not data else _decode_partial(data)
        raw = buf.raw[:got.value]
        nul = raw.find(b'\x00')
        if nul != -1:
            data += raw[:nul]
            break
        data += raw

    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def _decode_partial(data: bytes):
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def harvest(addresses: list, checkpoint_path: str = None) -> dict:
    """For each hex address string (GECV_STR.bin format, no '0x'), try to
    resolve the currently-loaded English text. Merges into an existing
    checkpoint JSON if present — never replaces an already-resolved entry
    with a miss, so repeated runs only ever add coverage."""
    results = {}
    if checkpoint_path and os.path.exists(checkpoint_path):
        with open(checkpoint_path, encoding='utf-8') as f:
            results = json.load(f)

    pid = find_pid('GER.exe')
    handle = open_process(pid)
    base, size = get_main_module(handle)

    resolved_this_run = 0
    for addr_hex in addresses:
        if results.get(addr_hex):
            continue  # already resolved by a previous run
        addr = base + int(addr_hex, 16)
        text = read_pointer_string(handle, addr, base, size)
        if text:
            results[addr_hex] = text
            resolved_this_run += 1

    if checkpoint_path:
        with open(checkpoint_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=2, ensure_ascii=False, sort_keys=True)

    total = len(addresses)
    covered = sum(1 for a in addresses if results.get(a))
    print(f"Resolvidos nesta execução: {resolved_this_run}")
    print(f"Cobertura total: {covered}/{total} endereços ({covered * 100 // total if total else 0}%)")
    return results


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    gecv_str_path, checkpoint_path = sys.argv[1], sys.argv[2]

    parsed = parse_gecv_str(gecv_str_path)
    addresses = [s['address'] for s in parsed['strings']]
    harvest(addresses, checkpoint_path)


if __name__ == '__main__':
    main()
