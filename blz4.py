"""
BLZ4 container used inside .pres payloads (bin.qpck).

Layout, transcribed from GECV's BLZ4Utils.cs so packing stays byte-compatible
with what the game's loader expects:

    0x00  magic 'blz4'
    0x04  unpacked_size (i32)
    0x08  zerozero (i64, always 0)
    0x10  md5 (16 bytes) of the *uncompressed* data
    0x20  chunks: u16 compressed_length + that many zlib bytes, repeated.
          A length of 0 means "the remainder of the file is raw, unpacked".

The chunking has one non-obvious twist. The payload is split with
SplitBytes(data, BLOCK_SIZE), which puts the *remainder* (len % BLOCK_SIZE) first and
then the full 32KB blocks. When there is more than one block the writer emits
the LAST block first and the rest after it, and the reader rotates them back
(block_list[1:] + block_list[:1]). Get that rotation wrong and the file
decompresses into scrambled data instead of failing loudly.
"""
import hashlib
import struct
import zlib

MAGIC = b'blz4'
# The game's own files are split in 64 KB blocks (checked against ~29,500 original
# entries: <64K -> 1 block, 64-96K -> 2, 146K -> 3). GECV's 32768 produced more
# blocks than the loader expects for anything over 32 KB and crashed the game.
BLOCK_SIZE = 65536
HEADER_SIZE = 0x20


def is_blz4(data: bytes) -> bool:
    return len(data) >= 4 and data[:4] == MAGIC


def _split_blocks(data: bytes) -> list:
    """Mirror of BLZ4Utils.SplitBytes: element 0 is the leading remainder
    (possibly empty), then consecutive BLOCK_SIZE blocks."""
    first = len(data) % BLOCK_SIZE
    blocks = [data[:first]]
    for i in range(first, len(data), BLOCK_SIZE):
        blocks.append(data[i:i + BLOCK_SIZE])
    return blocks


def unpack(data: bytes) -> bytes:
    if not is_blz4(data):
        raise ValueError('não é um bloco blz4')
    if len(data) <= HEADER_SIZE + 2:
        raise ValueError(f'blz4 truncado: {len(data)} bytes')

    unpacked_size = struct.unpack_from('<i', data, 4)[0]
    pos = HEADER_SIZE
    chunks = []
    raw = False
    while pos < len(data):
        (chunk_size,) = struct.unpack_from('<H', data, pos)
        pos += 2
        if chunk_size == 0:
            chunks.append(data[pos:])
            raw = True
            break
        chunks.append(data[pos:pos + chunk_size])
        pos += chunk_size

    if not chunks:
        raise ValueError('blz4 sem blocos')

    if raw:
        return chunks[0]

    ordered = chunks[1:] + chunks[:1]
    out = b''.join(zlib.decompress(c) for c in ordered)
    if len(out) != unpacked_size:
        raise ValueError(f'blz4: tamanho {len(out)} != declarado {unpacked_size}')
    return out


def pack(data: bytes) -> bytes:
    out = bytearray()
    out += MAGIC
    out += struct.pack('<i', len(data))
    out += struct.pack('<q', 0)
    out += hashlib.md5(data).digest()

    blocks = _split_blocks(data)
    compressed = [zlib.compress(b, 9) for b in blocks]
    order = ([compressed[-1]] + compressed[:-1]) if len(compressed) > 1 else compressed

    for c in order:
        if len(c) > 0xFFFF:
            raise ValueError(f'bloco comprimido grande demais para u16: {len(c)}')
        out += struct.pack('<H', len(c))
        out += c
    return bytes(out)
