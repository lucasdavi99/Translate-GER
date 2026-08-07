"""
Attach as a Win32 debugger to GER.exe and set hardware (data) breakpoints on
the two "current dialogue text pointer" slots (0x1ad034, 0x1ad04c). A data
breakpoint traps *after* the write completes but *before* any following
instruction runs — so by the time our debug-event handler gets control, the
game has just stored a pointer to a freshly-loaded string and hasn't yet
consumed it (e.g. baked it into glyphs). We read that string, and if it
matches a known DB original, we swap the pointer to point at our translated
text before resuming the thread — closing the race that external polling
couldn't.

Only one debugger can attach to a process at a time, and this pauses that
one thread very briefly per text change (imperceptible) — no permanent
changes to any file; killing this script and/or restarting the game returns
everything to normal.
"""
import ctypes
from ctypes import wintypes
import sqlite3
import sys
import struct

WATCH_ADDRS = [0x1ad034, 0x1ad04c]

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

DEBUG_PROCESS = 0x00000001
DBG_CONTINUE = 0x00010002
DBG_EXCEPTION_NOT_HANDLED = 0x80010001
INFINITE = 0xFFFFFFFF

EXCEPTION_DEBUG_EVENT = 1
CREATE_THREAD_DEBUG_EVENT = 2
CREATE_PROCESS_DEBUG_EVENT = 3
EXIT_THREAD_DEBUG_EVENT = 4
EXIT_PROCESS_DEBUG_EVENT = 5
LOAD_DLL_DEBUG_EVENT = 6
UNLOAD_DLL_DEBUG_EVENT = 7
OUTPUT_DEBUG_STRING_EVENT = 8
RIP_EVENT = 9

EXCEPTION_SINGLE_STEP = 0x80000004
EXCEPTION_BREAKPOINT = 0x80000003

CONTEXT_i386 = 0x00010000
CONTEXT_DEBUG_REGISTERS = CONTEXT_i386 | 0x00000010
CONTEXT_FULL = CONTEXT_i386 | 0x00000001 | 0x00000002 | 0x00000004

THREAD_ALL_ACCESS = 0x1F03FF
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
PAGE_READWRITE = 0x04


class FLOATING_SAVE_AREA(ctypes.Structure):
    _fields_ = [
        ("ControlWord", wintypes.DWORD), ("StatusWord", wintypes.DWORD),
        ("TagWord", wintypes.DWORD), ("ErrorOffset", wintypes.DWORD),
        ("ErrorSelector", wintypes.DWORD), ("DataOffset", wintypes.DWORD),
        ("DataSelector", wintypes.DWORD), ("RegisterArea", ctypes.c_ubyte * 80),
        ("Cr0NpxState", wintypes.DWORD),
    ]


class CONTEXT(ctypes.Structure):
    _fields_ = [
        ("ContextFlags", wintypes.DWORD),
        ("Dr0", wintypes.DWORD), ("Dr1", wintypes.DWORD),
        ("Dr2", wintypes.DWORD), ("Dr3", wintypes.DWORD),
        ("Dr6", wintypes.DWORD), ("Dr7", wintypes.DWORD),
        ("FloatSave", FLOATING_SAVE_AREA),
        ("SegGs", wintypes.DWORD), ("SegFs", wintypes.DWORD),
        ("SegEs", wintypes.DWORD), ("SegDs", wintypes.DWORD),
        ("Edi", wintypes.DWORD), ("Esi", wintypes.DWORD),
        ("Ebx", wintypes.DWORD), ("Edx", wintypes.DWORD),
        ("Ecx", wintypes.DWORD), ("Eax", wintypes.DWORD),
        ("Ebp", wintypes.DWORD), ("Eip", wintypes.DWORD),
        ("SegCs", wintypes.DWORD), ("EFlags", wintypes.DWORD),
        ("Esp", wintypes.DWORD), ("SegSs", wintypes.DWORD),
        ("ExtendedRegisters", ctypes.c_ubyte * 512),
    ]


class EXCEPTION_RECORD(ctypes.Structure):
    pass


EXCEPTION_RECORD._fields_ = [
    ("ExceptionCode", wintypes.DWORD), ("ExceptionFlags", wintypes.DWORD),
    ("ExceptionRecord", ctypes.POINTER(EXCEPTION_RECORD)),
    ("ExceptionAddress", wintypes.LPVOID), ("NumberParameters", wintypes.DWORD),
    ("ExceptionInformation", ctypes.c_void_p * 15),
]


class EXCEPTION_DEBUG_INFO(ctypes.Structure):
    _fields_ = [("ExceptionRecord", EXCEPTION_RECORD), ("dwFirstChance", wintypes.DWORD)]


class DEBUG_EVENT_UNION(ctypes.Union):
    _fields_ = [
        ("Exception", EXCEPTION_DEBUG_INFO),
        ("_pad", ctypes.c_ubyte * 88),
    ]


class DEBUG_EVENT(ctypes.Structure):
    _fields_ = [
        ("dwDebugEventCode", wintypes.DWORD),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
        ("u", DEBUG_EVENT_UNION),
    ]


kernel32.DebugActiveProcess.argtypes = [wintypes.DWORD]
kernel32.WaitForDebugEvent.argtypes = [ctypes.POINTER(DEBUG_EVENT), wintypes.DWORD]
kernel32.ContinueDebugEvent.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.Wow64GetThreadContext.argtypes = [wintypes.HANDLE, ctypes.POINTER(CONTEXT)]
kernel32.Wow64SetThreadContext.argtypes = [wintypes.HANDLE, ctypes.POINTER(CONTEXT)]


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


def set_hw_breakpoints(thread_handle, addrs):
    ctx = CONTEXT()
    ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS
    if not kernel32.Wow64GetThreadContext(thread_handle, ctypes.byref(ctx)):
        raise ctypes.WinError(ctypes.get_last_error())

    ctx.Dr0 = addrs[0]
    ctx.Dr1 = addrs[1] if len(addrs) > 1 else 0
    # DR7: L0=bit0, L1=bit2 (local enable); R/W0=bits16-17, LEN0=bits18-19;
    # R/W1=bits20-21, LEN1=bits22-23. R/W=01 (write), LEN=11 (4 bytes).
    dr7 = 0
    dr7 |= (1 << 0)   # L0
    dr7 |= (0b01 << 16) | (0b11 << 18)  # RW0=write, LEN0=4 bytes
    if len(addrs) > 1:
        dr7 |= (1 << 2)  # L1
        dr7 |= (0b01 << 20) | (0b11 << 22)  # RW1=write, LEN1=4 bytes
    ctx.Dr7 = dr7

    ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS
    if not kernel32.Wow64SetThreadContext(thread_handle, ctypes.byref(ctx)):
        raise ctypes.WinError(ctypes.get_last_error())


def read_mem(handle, addr, size):
    buf = (ctypes.c_ubyte * size)()
    nread = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(nread))
    return bytes(buf) if ok else b''


def read_cstring(handle, addr, maxlen=2048) -> bytes:
    if not addr:
        return b''
    data = read_mem(handle, addr, maxlen)
    end = data.find(b'\x00')
    return data[:end] if end != -1 else data


def write_mem(handle, addr, data: bytes):
    written = ctypes.c_size_t(0)
    return bool(kernel32.WriteProcessMemory(handle, ctypes.c_void_p(addr), data, len(data), ctypes.byref(written)))


TH32CS_SNAPTHREAD = 0x00000004


class THREADENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD), ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", ctypes.c_long), ("tpDeltaPri", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
    ]


def list_thread_ids(pid: int) -> list:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    if snap == -1 or snap == 0:
        return []
    ids = []
    te = THREADENTRY32()
    te.dwSize = ctypes.sizeof(THREADENTRY32)
    if kernel32.Thread32First(snap, ctypes.byref(te)):
        while True:
            if te.th32OwnerProcessID == pid:
                ids.append(te.th32ThreadID)
            if not kernel32.Thread32Next(snap, ctypes.byref(te)):
                break
    kernel32.CloseHandle(snap)
    return ids


def main(duration_seconds=60):
    conn = sqlite3.connect('translations.db')
    cur = conn.cursor()
    cur.execute("SELECT original, translated FROM strings WHERE translated != ''")
    trans_map = {orig: tr for orig, tr in cur.fetchall()}
    trans_map['Go up the stairs and take the Section Elevator <br>to the Laboratory.'] = \
        'Suba as escadas e pegue o Elevador de Seção <br>até o Laboratório.'
    print(f'{len(trans_map)} translated string(s) loaded.')

    pid = find_pid('GER.exe')
    print(f'Attaching debugger to PID {pid}...')
    if not kernel32.DebugActiveProcess(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel32.DebugSetProcessKillOnExit(False)

    hw_bp_set_threads = set()

    # Arm breakpoints on every thread that already existed before we attached —
    # CREATE_THREAD_DEBUG_EVENT only fires for threads spawned *after* attach.
    for tid in list_thread_ids(pid):
        th = kernel32.OpenThread(THREAD_ALL_ACCESS, False, tid)
        if th:
            try:
                set_hw_breakpoints(th, WATCH_ADDRS)
                hw_bp_set_threads.add(tid)
                print(f'HW breakpoints armed on pre-existing thread {tid}')
            except Exception as e:
                print(f'Could not arm breakpoints on thread {tid}: {e}')
            kernel32.CloseHandle(th)

    process_handle_cache = {}

    def get_process_handle(dw_pid):
        if dw_pid not in process_handle_cache:
            PROCESS_ALL_ACCESS = 0x1F0FFF
            process_handle_cache[dw_pid] = kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, dw_pid)
        return process_handle_cache[dw_pid]

    patched_count = 0
    import time
    t0 = time.time()

    ev = DEBUG_EVENT()
    try:
        while time.time() - t0 < duration_seconds:
            if not kernel32.WaitForDebugEvent(ctypes.byref(ev), 200):
                continue

            code = ev.dwDebugEventCode
            continue_status = DBG_CONTINUE

            if code == CREATE_PROCESS_DEBUG_EVENT or code == CREATE_THREAD_DEBUG_EVENT:
                th = kernel32.OpenThread(THREAD_ALL_ACCESS, False, ev.dwThreadId)
                if th and ev.dwThreadId not in hw_bp_set_threads:
                    try:
                        set_hw_breakpoints(th, WATCH_ADDRS)
                        hw_bp_set_threads.add(ev.dwThreadId)
                        print(f'HW breakpoints armed on thread {ev.dwThreadId}')
                    except Exception as e:
                        print(f'Could not arm breakpoints on thread {ev.dwThreadId}: {e}')
                if th:
                    kernel32.CloseHandle(th)

            elif code == EXCEPTION_DEBUG_EVENT:
                exc = ev.u.Exception.ExceptionRecord
                if exc.ExceptionCode == EXCEPTION_SINGLE_STEP:
                    th = kernel32.OpenThread(THREAD_ALL_ACCESS, False, ev.dwThreadId)
                    ph = get_process_handle(ev.dwProcessId)
                    ctx = CONTEXT()
                    ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS
                    kernel32.Wow64GetThreadContext(th, ctypes.byref(ctx))
                    dr6 = ctx.Dr6

                    for i, addr in enumerate(WATCH_ADDRS):
                        if dr6 & (1 << i):
                            ptr_bytes = read_mem(ph, addr, 4)
                            if len(ptr_bytes) == 4:
                                ptr = struct.unpack('<I', ptr_bytes)[0]
                                text_bytes = read_cstring(ph, ptr)
                                try:
                                    text = text_bytes.decode('utf-8')
                                except UnicodeDecodeError:
                                    text = None
                                if text and text in trans_map:
                                    translated = trans_map[text]
                                    data_t = translated.encode('utf-8') + b'\x00'
                                    alloc = kernel32.VirtualAllocEx(
                                        ph, None, len(data_t), MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE
                                    )
                                    write_mem(ph, alloc, data_t)
                                    write_mem(ph, addr, struct.pack('<I', alloc))
                                    patched_count += 1
                                    print(f'[{addr:#x}] intercepted+patched: {text[:50]!r}')
                                elif text:
                                    print(f'[{addr:#x}] seen, no translation: {text[:50]!r}')

                    # Clear DR6 (must be done manually per Intel docs) and resume.
                    ctx.Dr6 = 0
                    ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS
                    kernel32.Wow64SetThreadContext(th, ctypes.byref(ctx))
                    kernel32.CloseHandle(th)
                    continue_status = DBG_CONTINUE
                else:
                    continue_status = DBG_EXCEPTION_NOT_HANDLED

            kernel32.ContinueDebugEvent(ev.dwProcessId, ev.dwThreadId, continue_status)
    finally:
        kernel32.DebugActiveProcessStop(pid)
        print(f'Detached. Patched {patched_count} time(s).')


if __name__ == '__main__':
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    main(secs)
