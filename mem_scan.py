"""
Locate the in-EXE pointer address for a known English string in a running
GER.exe (32-bit) process, and (optionally) find every other place in the
process's own memory that holds a pointer to that string. This is how we
recover the "AAAAAAAA" address GECV_STR.bin uses, without a disassembler:
scan for the string's bytes, then scan for who points at it.

Usage:
  python3 mem_scan.py find "Get on with it! First, go get your medical checkup."
  python3 mem_scan.py findall  # scan every DB-translated string, print a report
"""
import ctypes
from ctypes import wintypes
import sys
import struct
import sqlite3

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
LIST_MODULES_32BIT = 0x01
LIST_MODULES_ALL = 0x03

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)


class MODULEINFO(ctypes.Structure):
    _fields_ = [
        ("lpBaseOfDll", wintypes.LPVOID),
        ("SizeOfImage", wintypes.DWORD),
        ("EntryPoint", wintypes.LPVOID),
    ]


def find_pid(image_name: str) -> int:
    import subprocess
    out = subprocess.run(
        ['tasklist', '/FI', f'IMAGENAME eq {image_name}', '/FO', 'CSV', '/NH'],
        capture_output=True, text=True,
    ).stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if parts and parts[0].lower() == image_name.lower():
            return int(parts[1])
    raise RuntimeError(f"{image_name} não está rodando")


def open_process(pid: int):
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION,
        False, pid,
    )
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def get_main_module(handle) -> tuple:
    """Returns (base_address, size_of_image) for the process's main (.exe) module."""
    needed = wintypes.DWORD()
    buf_count = 64
    while True:
        arr = (wintypes.HMODULE * buf_count)()
        ok = psapi.EnumProcessModulesEx(
            handle, arr, ctypes.sizeof(arr), ctypes.byref(needed), LIST_MODULES_32BIT
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        got = needed.value // ctypes.sizeof(wintypes.HMODULE)
        if got <= buf_count:
            break
        buf_count = got

    # First module returned is always the main executable module.
    hmod = arr[0]
    info = MODULEINFO()
    if not psapi.GetModuleInformation(handle, hmod, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(ctypes.cast(hmod, ctypes.c_void_p).value), info.SizeOfImage


def read_readable_region(handle, base: int, size: int) -> bytes:
    """Best-effort bulk read of [base, base+size); unreadable sub-regions come
    back as zero bytes rather than aborting the whole read."""
    buf = bytearray(size)
    chunk = 4 * 1024 * 1024
    offset = 0
    while offset < size:
        n = min(chunk, size - offset)
        local = (ctypes.c_ubyte * n)()
        bytes_read = ctypes.c_size_t(0)
        ok = kernel32.ReadProcessMemory(
            handle, ctypes.c_void_p(base + offset), local, n, ctypes.byref(bytes_read)
        )
        if ok:
            buf[offset:offset + n] = bytes(local)
        offset += n
    return bytes(buf)


def find_string_addrs(image: bytes, base: int, needle: bytes) -> list:
    addrs = []
    start = 0
    while True:
        idx = image.find(needle, start)
        if idx == -1:
            break
        addrs.append(base + idx)
        start = idx + 1
    return addrs


def find_pointer_addrs(image: bytes, base: int, target_addr: int) -> list:
    needle = struct.pack('<I', target_addr)
    addrs = []
    start = 0
    while True:
        idx = image.find(needle, start)
        if idx == -1:
            break
        addrs.append(base + idx)
        start = idx + 4
    return addrs


def cmd_find(text: str):
    pid = find_pid('GER.exe')
    print(f'PID: {pid}')
    handle = open_process(pid)
    base, size = get_main_module(handle)
    print(f'Module base: {base:#x}  size: {size:#x} ({size} bytes)')

    print('Reading module memory...')
    image = read_readable_region(handle, base, size)

    needle = text.encode('utf-8') + b'\x00'
    str_addrs = find_string_addrs(image, base, needle)
    print(f'String occurrences found: {len(str_addrs)}')
    for a in str_addrs:
        print(f'  string at {a:#x} (rel {a - base:#x})')

    for str_addr in str_addrs:
        ptr_addrs = find_pointer_addrs(image, base, str_addr)
        print(f'  pointers to {str_addr:#x}: {len(ptr_addrs)}')
        for p in ptr_addrs:
            print(f'    pointer at {p:#x} (rel {p - base:#x})')


def cmd_findall(file_id_filter=None, limit=None):
    pid = find_pid('GER.exe')
    print(f'PID: {pid}')
    handle = open_process(pid)
    base, size = get_main_module(handle)
    print(f'Module base: {base:#x}  size: {size:#x} ({size} bytes)')
    print('Reading module memory (this can take a bit)...')
    image = read_readable_region(handle, base, size)

    conn = sqlite3.connect('translations.db')
    cur = conn.cursor()
    q = "SELECT file_id, string_index, original, translated FROM strings WHERE translated != ''"
    params = []
    if file_id_filter:
        q += " AND file_id=?"
        params.append(file_id_filter)
    if limit:
        q += f" LIMIT {int(limit)}"
    cur.execute(q, params)
    rows = cur.fetchall()
    print(f'{len(rows)} translated string(s) in DB to look for.')

    results = []
    for file_id, string_index, original, translated in rows:
        needle = original.encode('utf-8') + b'\x00'
        str_addrs = find_string_addrs(image, base, needle)
        if len(str_addrs) != 1:
            print(f'[{file_id}:{string_index}] SKIP — string occurs {len(str_addrs)}x in memory: {original[:50]!r}')
            continue
        str_addr = str_addrs[0]
        ptr_addrs = find_pointer_addrs(image, base, str_addr)
        if len(ptr_addrs) != 1:
            print(f'[{file_id}:{string_index}] SKIP — {len(ptr_addrs)} pointer(s) found for: {original[:50]!r}')
            continue
        rel = ptr_addrs[0] - base
        print(f'[{file_id}:{string_index}] OK — rel addr {rel:#010x} : {original[:50]!r}')
        results.append((rel, translated))

    print(f'\n{len(results)}/{len(rows)} strings resolved to a unique address.')
    return results


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == 'find':
        cmd_find(sys.argv[2])
    elif cmd == 'findall':
        cmd_findall()
    else:
        print(__doc__)
