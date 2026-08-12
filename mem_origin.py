"""
Find a string in the running GER.exe and report WHICH FILE (if any) backs the
memory it lives in.

mem_scan.py answers "where is this text in memory"; this answers the follow-up
we actually need: "which file did the game load it from". It walks the whole
address space with VirtualQueryEx, searches every committed region, and for
each hit asks the kernel (GetMappedFileNameW) for the file mapped at that
address. A hit in MEM_MAPPED memory names its file directly; a hit in
MEM_PRIVATE means the game parsed/copied it into the heap, and the region's
neighbours are the only clue left.

Read-only: opens the process with PROCESS_VM_READ | PROCESS_QUERY_INFORMATION
and never writes.

Usage:
  python3 mem_origin.py "Go up the stairs and take the Section Elevator"
"""
import ctypes
from ctypes import wintypes
import sys

from mem_scan import find_pid, open_process

MEM_COMMIT = 0x1000
MEM_IMAGE = 0x1000000
MEM_MAPPED = 0x40000
MEM_PRIVATE = 0x20000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)

TYPE_NAMES = {MEM_IMAGE: 'IMAGE (exe/dll)', MEM_MAPPED: 'MAPPED (arquivo)', MEM_PRIVATE: 'PRIVATE (heap)'}


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ('BaseAddress', ctypes.c_void_p),
        ('AllocationBase', ctypes.c_void_p),
        ('AllocationProtect', wintypes.DWORD),
        ('RegionSize', ctypes.c_size_t),
        ('State', wintypes.DWORD),
        ('Protect', wintypes.DWORD),
        ('Type', wintypes.DWORD),
    ]


def mapped_file_name(handle, address: int) -> str:
    buf = ctypes.create_unicode_buffer(1024)
    n = psapi.GetMappedFileNameW(handle, ctypes.c_void_p(address), buf, 1024)
    return buf.value if n else ''


def scan(needle: str, encoding: str = 'utf-8'):
    pid = find_pid('GER.exe')
    handle = open_process(pid)
    print(f'PID {pid}; procurando {needle!r} como {encoding}')

    # The engine converts table text to UCS-4 before drawing it
    # (see the exe's own tr2GetUcs4StringByIDAH / textUCS4toUTF8Buf symbols),
    # so a displayed line may only exist in memory as utf-32-le.
    target = needle.encode(encoding)
    address = 0
    hits = 0
    mbi = MEMORY_BASIC_INFORMATION()

    # GER.exe is 32-bit but large-address-aware, so under WOW64 its user
    # space runs to 4GB — stopping at the classic 2GB line silently skips
    # every allocation above it.
    while address < 0xFFFF0000:
        if not kernel32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                       ctypes.byref(mbi), ctypes.sizeof(mbi)):
            address += 0x1000
            continue
        size = mbi.RegionSize
        if (mbi.State == MEM_COMMIT
                and not (mbi.Protect & (PAGE_GUARD | PAGE_NOACCESS))
                and size):
            # Walk the region in windows, overlapping by len(target)-1 so a
            # match straddling a window boundary is never missed. Reading
            # only the first window silently skipped anything past it in the
            # game's larger (>64MB) heaps.
            CHUNK = 32 * 1024 * 1024
            overlap = len(target) - 1
            pos = 0
            while pos < size:
                want = min(CHUNK, size - pos)
                buf = (ctypes.c_ubyte * want)()
                read = ctypes.c_size_t(0)
                ok = kernel32.ReadProcessMemory(
                    handle, ctypes.c_void_p(mbi.BaseAddress + pos),
                    buf, want, ctypes.byref(read))
                if not ok or not read.value:
                    pos += want
                    continue
                data = bytes(buf[:read.value])
                start = 0
                while True:
                    i = data.find(target, start)
                    if i == -1:
                        break
                    hits += 1
                    hit_addr = mbi.BaseAddress + pos + i
                    kind = TYPE_NAMES.get(mbi.Type, hex(mbi.Type))
                    fname = mapped_file_name(handle, mbi.BaseAddress)
                    print(f'  HIT @ {hit_addr:#x}  regiao {mbi.BaseAddress:#x} '
                          f'({size} bytes)  tipo={kind}')
                    if fname:
                        print(f'       arquivo mapeado: {fname}')
                    ctx = data[max(0, i - 60): i + 160]
                    print(f'       contexto: {ctx!r}')
                    start = i + 1
                if want < CHUNK:
                    break
                pos += want - overlap
        address = (mbi.BaseAddress or 0) + (size or 0x1000)

    print(f'total de ocorrencias: {hits}')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    scan(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'utf-8')
