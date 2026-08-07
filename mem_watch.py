"""
Poll the two "current dialogue text" pointer slots we found (0x1ad034,
0x1ad04c) and, the instant either one changes to point at a string that
matches a known DB original, immediately overwrite it with the translated
text — before the renderer has a chance to bake the glyph layout for that
frame. Run this BEFORE re-triggering the dialogue in-game.
"""
import ctypes
import struct
import sqlite3
import time
import sys
import mem_scan as m

WATCH_ADDRS = [0x1ad034, 0x1ad04c]
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
PAGE_READWRITE = 0x04


def read_cstring(handle, addr, maxlen=1024) -> bytes:
    if addr == 0:
        return b''
    buf = (ctypes.c_ubyte * maxlen)()
    nread = ctypes.c_size_t(0)
    ok = ctypes.windll.kernel32.ReadProcessMemory(handle, ctypes.c_void_p(addr), buf, maxlen, ctypes.byref(nread))
    if not ok:
        return b''
    data = bytes(buf)
    end = data.find(b'\x00')
    return data[:end] if end != -1 else data


def main(duration_seconds=25):
    conn = sqlite3.connect('translations.db')
    cur = conn.cursor()
    cur.execute("SELECT original, translated FROM strings WHERE translated != ''")
    trans_map = {orig: tr for orig, tr in cur.fetchall()}
    trans_map['Go up the stairs and take the Section Elevator <br>to the Laboratory.'] = \
        'Suba as escadas e pegue o Elevador de Seção <br>até o Laboratório.'
    print(f'{len(trans_map)} translated string(s) loaded from DB.')

    pid = m.find_pid('GER.exe')
    handle = m.open_process(pid)
    print(f'Watching PID {pid} for {duration_seconds}s... trigger the dialogue now.')

    last_seen = {a: None for a in WATCH_ADDRS}
    patched_count = 0
    t0 = time.time()
    while time.time() - t0 < duration_seconds:
        for addr in WATCH_ADDRS:
            buf = (ctypes.c_uint32 * 1)()
            nread = ctypes.c_size_t(0)
            ok = ctypes.windll.kernel32.ReadProcessMemory(handle, ctypes.c_void_p(addr), buf, 4, ctypes.byref(nread))
            if not ok:
                continue
            ptr = buf[0]
            if ptr == last_seen[addr] or ptr == 0:
                continue
            last_seen[addr] = ptr

            text_bytes = read_cstring(handle, ptr)
            try:
                text = text_bytes.decode('utf-8')
            except UnicodeDecodeError:
                continue

            if text in trans_map:
                translated = trans_map[text]
                print(f'[{addr:#x}] MATCH: {text[:60]!r} -> patching')
                data_t = translated.encode('utf-8') + b'\x00'
                alloc_addr = ctypes.windll.kernel32.VirtualAllocEx(
                    handle, None, len(data_t), MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE
                )
                w = ctypes.c_size_t(0)
                ctypes.windll.kernel32.WriteProcessMemory(handle, ctypes.c_void_p(alloc_addr), data_t, len(data_t), ctypes.byref(w))
                newval = struct.pack('<I', alloc_addr)
                w2 = ctypes.c_size_t(0)
                ctypes.windll.kernel32.WriteProcessMemory(handle, ctypes.c_void_p(addr), newval, 4, ctypes.byref(w2))
                patched_count += 1
            else:
                print(f'[{addr:#x}] seen (no translation): {text[:60]!r}')
        # no sleep — tight busy-poll for minimum latency

    print(f'Done. Patched {patched_count} time(s).')


if __name__ == '__main__':
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    main(secs)
