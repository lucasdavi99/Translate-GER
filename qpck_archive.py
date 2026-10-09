import os
import struct
from collections import namedtuple

QPCK_MAGIC = 0x37402858
QPCK_HEADER_SIZE = 8
QPCK_ENTRY_SIZE = 20  # int64 offset + int64 hash + int32 size

CHUNK_SIZE = 4 * 1024 * 1024

QpckEntry = namedtuple('QpckEntry', ['index', 'offset', 'hash', 'size'])


def read_index(qpck_path: str) -> list:
    """Read the magic + count + entry table of a .qpck file (never the file data)."""
    with open(qpck_path, 'rb') as f:
        header = f.read(QPCK_HEADER_SIZE)
        if len(header) < QPCK_HEADER_SIZE:
            raise ValueError(f"Arquivo .qpck muito pequeno: {qpck_path}")
        magic, count = struct.unpack('<ii', header)
        if magic != QPCK_MAGIC:
            raise ValueError(f"Magic .qpck inválido: {magic:#x} (esperado {QPCK_MAGIC:#x})")

        table = f.read(count * QPCK_ENTRY_SIZE)
        if len(table) < count * QPCK_ENTRY_SIZE:
            raise ValueError(f"Tabela de índice truncada em {qpck_path}")

        entries = []
        for i in range(count):
            # hash is read as unsigned so its hex form (used in filenames) matches
            # the raw 8-byte pattern regardless of whether the top bit is set —
            # a signed read would render high-bit hashes as e.g. "-...41" instead
            # of "FFFF...41" and break every filename/lookup built from it.
            offset, file_hash, size = struct.unpack_from('<qQi', table, i * QPCK_ENTRY_SIZE)
            entries.append(QpckEntry(index=i, offset=offset, hash=file_hash, size=size))
        return entries


def patch_entries(qpck_path: str, patches: dict, progress_cb=None) -> dict:
    """Replace entries without rewriting the archive.

    Readers locate entries purely through the offset/size table, so new bytes
    are appended at the end of the file and each entry's table row is
    repointed at them; the old bytes stay behind as dead space (reclaimed by
    compact_qpck). The archive is opened once for the whole batch — thousands
    of edits would otherwise re-read the 92k-row index each time. `patches`
    maps entry index -> new bytes. Returns the undo table (index -> old
    offset/size/hash) so the whole batch can be rolled back at once.
    """
    entries = read_index(qpck_path)
    undo = {}
    done = 0
    total = len(patches)

    with open(qpck_path, 'r+b') as f:
        f.seek(0, os.SEEK_END)
        cursor = f.tell()
        for index, new_data in patches.items():
            if not 0 <= index < len(entries):
                raise IndexError(f"Índice fora do intervalo: {index} (total {len(entries)})")
            old = entries[index]
            undo[index] = {'offset': old.offset, 'size': old.size, 'hash': old.hash}

            f.seek(cursor)
            f.write(new_data)
            f.seek(QPCK_HEADER_SIZE + index * QPCK_ENTRY_SIZE)
            f.write(struct.pack('<qQi', cursor, old.hash, len(new_data)))
            cursor += len(new_data)

            done += 1
            if progress_cb:
                progress_cb(done, total)

    return undo


def restore_entries(qpck_path: str, undo: dict) -> int:
    """Roll back a patch_entries() batch. Keys may be str (JSON round-trip)."""
    with open(qpck_path, 'r+b') as f:
        for index, old in undo.items():
            f.seek(QPCK_HEADER_SIZE + int(index) * QPCK_ENTRY_SIZE)
            f.write(struct.pack('<qQi', old['offset'], old['hash'], old['size']))
    return len(undo)


def compact_qpck(qpck_path: str, output_path: str = None, progress_cb=None) -> dict:
    """Rewrite an archive so its data is contiguous again.

    patch_entries appends and orphans the bytes they replace, so an
    archive that has been patched repeatedly carries dead space. This streams
    each entry through in index order using the archive's own table — no
    extraction to disk, unlike build_qpck() — and writes a fresh index.
    Passing no output_path compacts in place via a temporary file.
    """
    entries = read_index(qpck_path)
    in_place = output_path is None
    target = (qpck_path + '.compact.tmp') if in_place else output_path

    offset = QPCK_HEADER_SIZE + len(entries) * QPCK_ENTRY_SIZE
    layout = []
    for e in entries:
        layout.append((e, offset))
        offset += e.size

    total = len(entries)
    with open(qpck_path, 'rb') as src, open(target, 'wb') as out:
        out.write(struct.pack('<ii', QPCK_MAGIC, total))
        for e, new_offset in layout:
            out.write(struct.pack('<qQi', new_offset, e.hash, e.size))

        for i, (e, _) in enumerate(layout):
            src.seek(e.offset)
            remaining = e.size
            while remaining > 0:
                chunk = src.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ValueError(f"EOF inesperado compactando a entrada {e.index}")
                out.write(chunk)
                remaining -= len(chunk)
            if progress_cb:
                progress_cb(i + 1, total)

    old_size = os.path.getsize(qpck_path)
    new_size = os.path.getsize(target)
    if in_place:
        os.replace(target, qpck_path)

    return {
        'path': qpck_path if in_place else target,
        'file_count': total,
        'old_size': old_size,
        'new_size': new_size,
        'reclaimed': old_size - new_size,
    }
