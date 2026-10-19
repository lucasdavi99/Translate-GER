"""
Parser/writer for the game's `kst1` tables (mission_trial.kst: mission names,
descriptions, field/time-limit lines). Reverse engineered from the PC build; the
header is identical in every language, so nothing in it depends on the text.

Layout:

    [0x00 'kst1' header][record tables ... u32 pointers into the string pool ...]
    [string pool, to end of file]

Each pool string is `u16 length` (text bytes + NUL) + UTF-8 text + NUL, and the
next string starts on a 2-byte boundary (one pad byte after odd lengths).
Records reference strings by absolute file offset, as aligned u32 values.
Several records can share one string (empty strings above all), so a string
has a list of references, not one.
"""
import struct

MAGIC = b'kst1'
# The pool is the longest chain of well-formed strings that ends exactly at
# EOF; start looking after the header and the record tables' fixed prefix.
SEARCH_FROM = 0x1000


def _read_string(data: bytes, pos: int):
    if pos < 0 or pos + 2 > len(data):
        return None
    n = struct.unpack_from('<H', data, pos)[0]
    end = pos + 2 + n
    if n == 0 or end > len(data) or data[end - 1] != 0:
        return None
    text = data[pos + 2:end - 1]
    if any(b < 0x20 and b != 0x0A for b in text):
        return None
    try:
        text.decode('utf-8')
    except UnicodeDecodeError:
        return None
    return n, text


def _chain(data: bytes, pos: int):
    out = []
    while True:
        r = _read_string(data, pos)
        if not r:
            return out, pos
        out.append((pos, r[1].decode('utf-8')))
        pos += 2 + r[0]
        pos += pos & 1


def parse_kst(data: bytes) -> dict:
    """{'pool_start', 'strings': [{'offset','text','refs':[file offsets]}]}.
    Raises ValueError when the file does not look like a kst1 table."""
    if data[:4] != MAGIC:
        raise ValueError(f'magic kst1 inválido: {data[:4]!r}')

    best = None
    for pos in range(SEARCH_FROM, len(data) - 2, 2):
        chain, end = _chain(data, pos)
        if chain and end >= len(data) - 1:
            if best is None or len(chain) > len(best):
                best = chain
            break  # first start that chains to EOF is the earliest one
    if not best:
        raise ValueError('pool de strings não encontrado')

    pool_start = best[0][0]
    by_offset = {off: i for i, (off, _) in enumerate(best)}
    refs = [[] for _ in best]
    for o in range(0, pool_start - 3, 4):
        v = struct.unpack_from('<I', data, o)[0]
        i = by_offset.get(v)
        if i is not None:
            refs[i].append(o)

    strings = [{'offset': off, 'text': text, 'refs': refs[i]}
               for i, (off, text) in enumerate(best)]
    orphans = [s['offset'] for s in strings if not s['refs']]
    if orphans:
        raise ValueError(f'{len(orphans)} string(s) sem ponteiro, p.ex. 0x{orphans[0]:x}')
    return {'pool_start': pool_start, 'strings': strings}


def build_kst(data: bytes, parsed: dict, new_texts: list) -> bytes:
    """Rewrite the pool with `new_texts` (same order/length as
    parsed['strings']) and repoint every reference."""
    strings = parsed['strings']
    if len(new_texts) != len(strings):
        raise ValueError('número de strings diferente do original')

    out = bytearray(data[:parsed['pool_start']])
    for s, text in zip(strings, new_texts):
        raw = text.encode('utf-8') + b'\x00'
        if len(raw) > 0xFFFF:
            raise ValueError(f'string longa demais ({len(raw)} bytes)')
        if len(out) & 1:
            out.append(0)
        pos = len(out)
        out += struct.pack('<H', len(raw)) + raw
        for ref in s['refs']:
            struct.pack_into('<I', out, ref, pos)
    return bytes(out)
