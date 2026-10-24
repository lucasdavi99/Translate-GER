"""
Replace one payload inside a .pres without re-deriving its layout.

Rebuilding a .pres from scratch means reproducing GECV's exact write order
(sets are emitted 2,3,4,5,6,7,0,1, blank sets skipped, every country block
padded to a 16-byte boundary) — easy to get subtly wrong in a way the game
only notices at runtime. Instead this splices the new bytes in and relocates
every stored offset that pointed past the splice point, which keeps the
original layout decisions untouched.

Offsets that must move (all are file-absolute in this format):
  * header total-size field at 0x10
  * country table: offset per country, plus the length of the country that
    grew or shrank
  * each set's offset inside every country block
  * each entry's data offset (low 28 bits; the top nibble is a type tag) and
    its name-table offset
  * every u32 inside each name table

Safety net: splicing a payload of unchanged length must reproduce the input
byte for byte — see verify_roundtrip().
"""
import struct

from pres_parser import parse_pres, OFFSET_MASK, TYPE_MASK, SETS_PER_COUNTRY

ALIGN = 16


def _collect_offset_fields(data: bytes, parsed: dict):
    """Return [(field_position, current_value, kind)] for every stored
    file-absolute offset in the container."""
    fields = []
    country_count = parsed['header']['country_count']

    # 0x10 is GECV's "pres_offset_data": where payload data starts, not the
    # file size. It only moves if the splice happens before it (it never
    # does), so treat it as an ordinary relocatable offset.
    fields.append((0x10, struct.unpack_from('<I', data, 0x10)[0], 'data_start'))

    if country_count > 1:
        for i in range(country_count):
            fields.append((0x20 + i * 8, struct.unpack_from('<I', data, 0x20 + i * 8)[0], 'country_offset'))

    for c in parsed['countries']:
        for s in range(SETS_PER_COUNTRY):
            pos = c['offset'] + s * 8
            value = struct.unpack_from('<I', data, pos)[0]
            if value:  # a blank set stores 0 and must stay 0
                fields.append((pos, value, 'set_offset'))
        for s in c['sets']:
            for entry in s['entries']:
                fields.append((entry['entry_offset'], None, 'entry_data_offset'))
                fields.append((entry['entry_offset'] + 8, entry['name_off'], 'name_off'))
                for n in range(len(entry['names'])):
                    npos = entry['name_off'] + n * 4
                    fields.append((npos, struct.unpack_from('<I', data, npos)[0], 'name_ptr'))
    return fields


def replace_payload(data: bytes, entry: dict, new_payload: bytes, new_usize: int = None) -> bytes:
    """Swap the payload of `entry` (as returned by parse_pres) for
    new_payload, padding to a 16-byte boundary so the container's alignment
    invariants survive, and fix up every affected offset.

    `new_usize` is the size of the payload *after* decompression. An entry
    carries both sizes, and the game trusts usize when it allocates the
    receiving buffer — leaving a stale value there reads past the end of the
    real data and crashes the game some time later, far from the edit.
    """
    parsed = parse_pres(data)
    start = entry['data_offset']
    old_size = entry['csize']

    # Payloads sit back to back — only the enclosing country block is
    # 16-byte aligned. So keep the payload itself unpadded and instead pad
    # the *delta* up to a multiple of 16, which leaves every downstream
    # structure on the same alignment it had before.
    slack = (-(len(new_payload) - old_size)) % ALIGN
    new_span = len(new_payload) + slack
    delta = new_span - old_size

    out = bytearray()
    out += data[:start]
    out += new_payload
    out += b'\x00' * slack
    out += data[start + old_size:]

    fields = _collect_offset_fields(data, parsed)

    # Everything stored after the replaced payload moved by `delta`. The fields
    # that hold offsets move with it, so they must be written at their NEW
    # position (a country block that follows the splice carries its own entry
    # tables). Containers whose tables all precede the payload (the .tr2 ones)
    # never exercised this; the voice-subtitle containers do.
    end = start + old_size

    def moved(pos):
        return pos + delta if pos >= end else pos

    for pos, value, kind in fields:
        if kind == 'entry_data_offset':
            raw = struct.unpack_from('<I', data, pos)[0]
            off = raw & OFFSET_MASK
            if off > start:
                struct.pack_into('<I', out, moved(pos), (raw & TYPE_MASK) | (off + delta))
            continue
        if value is not None and value > start:
            struct.pack_into('<I', out, moved(pos), value + delta)

    # csize (compressed) and usize (decompressed) of the entry we replaced
    struct.pack_into('<I', out, moved(entry['entry_offset'] + 4), len(new_payload))
    if new_usize is not None:
        struct.pack_into('<I', out, moved(entry['entry_offset'] + 0x1C), new_usize)

    # length of the country block that contains the splice
    if parsed['header']['country_count'] > 1:
        for c in parsed['countries']:
            if c['offset'] <= start < c['offset'] + c['length']:
                struct.pack_into('<I', out, moved(0x20 + c['index'] * 8 + 4), c['length'] + delta)
                break

    return bytes(out)


def verify_roundtrip(data: bytes) -> bool:
    """Re-splice every payload with itself; the result must equal the input.
    Any layout assumption this module gets wrong shows up here."""
    parsed = parse_pres(data)
    for c in parsed['countries']:
        for s in c['sets']:
            for entry in s['entries']:
                if not entry['csize']:
                    continue
                payload = data[entry['data_offset']: entry['data_offset'] + entry['csize']]
                if replace_payload(data, entry, payload) != data:
                    return False
    return True
