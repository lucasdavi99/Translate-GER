"""
Reader for the PC ".pres" resource container found inside bin.qpck — this is
where God Eater Resurrection keeps its dialogue/voice subtitles.

Structure (confirmed against the game's own files and HaoJun0823's GECV
010-editor template / PresPC.cs):

    header (0x20 bytes)
        0x00  magic  b'Pres'
        0x04  group_offset
        0x08  group_count
        0x0C  checksum
        0x10  header_binary_length
        0x14  8 zero bytes
        0x1C  country_count          -- 6 language blocks in practice
        0x20  country[country_count] { offset, length }

    country block (at country.offset)
        8 x set { offset, count }    -- offsets are FILE-ABSOLUTE, not
                                        block-relative

    file entry (at set.offset + i*0x20)
        0x00  raw_offset   -- top nibble is a type tag: 0xB = "virtual"
                              (name only, no payload), 0xF = packaged;
                              low 28 bits are the payload's file offset
        0x04  csize        -- payload length in bytes
        0x08  name_off     -- file offset of this entry's name table
        0x0C  name_count   -- entries in that table (<= 7)
        0x10  unk1, unk2, unk3, usize

    name table (at name_off): name_count x u32, each a file offset of a
    NUL-terminated UTF-8 string.

Subtitle text lives in packaged entries whose name is 'String_str'; the
speaker id sits in the sibling 'String_OwnerName' entry.
"""
import struct

MAGIC = b'Pres'
HEADER_SIZE = 0x20
SETS_PER_COUNTRY = 8
ENTRY_SIZE = 0x20
TYPE_MASK = 0xF0000000
OFFSET_MASK = 0x0FFFFFFF
TYPE_VIRTUAL = 0xB
TYPE_PACKED = 0xF

SUBTITLE_NAME = 'String_str'


def _cstr(data: bytes, offset: int) -> str:
    end = data.index(b'\x00', offset)
    return data[offset:end].decode('utf-8', errors='replace')


def parse_pres(data: bytes) -> dict:
    """Parse a .pres blob into {'header', 'countries': [[set, ...], ...]}.
    Every entry keeps its own file offsets so callers can patch payloads in
    place without re-deriving the layout."""
    if data[:4] != MAGIC:
        raise ValueError(f"Magic .pres inválido: {data[:4]!r}")

    country_count = struct.unpack_from('<I', data, 0x1C)[0]
    countries = []

    if country_count > 1:
        country_info = [
            struct.unpack_from('<II', data, 0x20 + i * 8)
            for i in range(country_count)
        ]
    else:
        country_info = [(HEADER_SIZE, len(data) - HEADER_SIZE)]

    for c_index, (c_offset, c_length) in enumerate(country_info):
        sets = []
        for s in range(SETS_PER_COUNTRY):
            s_offset, s_count = struct.unpack_from('<II', data, c_offset + s * 8)
            entries = []
            for i in range(s_count):
                pos = s_offset + i * ENTRY_SIZE
                raw_offset, csize, name_off, name_count = struct.unpack_from('<IIII', data, pos)
                unk1, unk2, unk3, usize = struct.unpack_from('<IIII', data, pos + 0x10)

                if name_count > 7:
                    raise ValueError(
                        f"name_count suspeito ({name_count}) em país {c_index} set {s} entrada {i}"
                    )

                names = []
                for n in range(name_count):
                    str_off = struct.unpack_from('<I', data, name_off + n * 4)[0]
                    names.append(_cstr(data, str_off))

                entries.append({
                    'entry_offset': pos,
                    'type': (raw_offset & TYPE_MASK) >> 28,
                    'data_offset': raw_offset & OFFSET_MASK,
                    'csize': csize,
                    'usize': usize,
                    'name_off': name_off,
                    'names': names,
                })
            sets.append({'set_index': s, 'offset': s_offset, 'count': s_count, 'entries': entries})
        countries.append({
            'index': c_index, 'offset': c_offset, 'length': c_length, 'sets': sets,
        })

    return {
        'header': {
            'group_offset': struct.unpack_from('<I', data, 0x04)[0],
            'group_count': struct.unpack_from('<I', data, 0x08)[0],
            'checksum': struct.unpack_from('<I', data, 0x0C)[0],
            'header_binary_length': struct.unpack_from('<I', data, 0x10)[0],
            'country_count': country_count,
        },
        'countries': countries,
    }


def entry_payload(data: bytes, entry: dict) -> bytes:
    if entry['type'] == TYPE_VIRTUAL:
        return b''
    return data[entry['data_offset']: entry['data_offset'] + entry['csize']]


def iter_subtitles(data: bytes, parsed: dict, country_index: int = 0):
    """Yield (entry, text) for every subtitle-bearing entry of one language
    block. Country 0 is the slot the game reads by default — it's the one the
    Chinese patch overwrites."""
    country = parsed['countries'][country_index]
    for s in country['sets']:
        for entry in s['entries']:
            if SUBTITLE_NAME not in entry['names']:
                continue
            payload = entry_payload(data, entry)
            if not payload:
                continue
            yield entry, payload.rstrip(b'\x00').decode('utf-8', errors='replace')


def patch_payload_inplace(data: bytearray, entry: dict, new_text: str) -> bool:
    """Overwrite an entry's payload with new_text, keeping the byte length
    identical (space-padded / rejected if too long). Keeping the size fixed
    means no offset in the file has to move — safe without a full repacker.
    Returns False if the text doesn't fit."""
    encoded = new_text.encode('utf-8')
    size = entry['csize']
    if len(encoded) > size:
        return False
    padded = encoded + b' ' * (size - len(encoded))
    start = entry['data_offset']
    data[start:start + size] = padded
    return True
