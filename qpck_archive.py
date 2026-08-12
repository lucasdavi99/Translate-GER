import os
import re
import struct
from collections import namedtuple

QPCK_MAGIC = 0x37402858
QPCK_HEADER_SIZE = 8
QPCK_ENTRY_SIZE = 20  # int64 offset + int64 hash + int32 size

EXTENSION_MAGIC = {
    0x46534e42: '.bnsf',
    0x6c566d47: '.gmvl',
    0x3272742e: '.tr2',
    0x73657250: '.pres',
    0x347a6c62: '.blz4',
}

NAME_RE = re.compile(r'^\d{8}_([0-9A-Fa-f]{16})')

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


def parse_hash_from_filename(filename: str):
    """Extract the 64-bit hash embedded in an extracted file's name (NNNNNNNN_HASH...)."""
    name = os.path.basename(filename)
    m = NAME_RE.match(name)
    if not m:
        return None
    return int(m.group(1), 16)


def _detect_extension(f, offset: int) -> str:
    f.seek(offset)
    magic_bytes = f.read(4)
    if len(magic_bytes) < 4:
        return '.bin'
    magic = struct.unpack('<i', magic_bytes)[0]
    return EXTENSION_MAGIC.get(magic, '.bin')


def extract_all(qpck_path: str, output_dir: str, progress_cb=None) -> list:
    """
    Extract every entry of a .qpck to output_dir, named
    {index+1:08d}_{hash:016X}{ext}. Returns a list of dicts describing
    each extracted file. Streams large entries in chunks.
    """
    entries = read_index(qpck_path)
    os.makedirs(output_dir, exist_ok=True)

    results = []
    total = len(entries)
    with open(qpck_path, 'rb') as f:
        for entry in entries:
            ext = _detect_extension(f, entry.offset)
            filename = f"{entry.index + 1:08d}_{entry.hash:016X}{ext}"
            out_path = os.path.join(output_dir, filename)

            f.seek(entry.offset)
            remaining = entry.size
            with open(out_path, 'wb') as out:
                while remaining > 0:
                    chunk = f.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise ValueError(
                            f"EOF inesperado extraindo entrada {entry.index} "
                            f"({filename}) de {qpck_path}"
                        )
                    out.write(chunk)
                    remaining -= len(chunk)

            results.append({
                'index': entry.index,
                'hash': entry.hash,
                'size': entry.size,
                'filename': filename,
                'path': out_path,
                'extension': ext,
            })

            if progress_cb:
                progress_cb(entry.index + 1, total)

    return results


def patch_entries(qpck_path: str, patches: dict, progress_cb=None) -> dict:
    """Apply many patch_entry() replacements in one pass over the file.

    Opening the archive once and appending every payload in a single walk
    matters at this scale: applying thousands of edits through patch_entry()
    would reopen and re-read the 92k-row index each time. `patches` maps
    entry index -> new bytes. Returns the undo table (index -> old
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

    patch_entry/patch_entries append and orphan the bytes they replace, so an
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


def patch_entry(qpck_path: str, index: int, new_data: bytes) -> dict:
    """Replace one entry's contents in place, without rewriting the archive.

    Readers locate entries purely through the offset/size table, so the new
    bytes can simply be appended and the entry's table row repointed at them.
    The old bytes stay behind as dead space — a few hundred KB against a
    multi-GB archive — which is a fair trade for turning a ~10 minute full
    rebuild into a couple of seconds. Returns the previous offset/size so the
    change can be undone.
    """
    entries = read_index(qpck_path)
    if not 0 <= index < len(entries):
        raise IndexError(f"Índice fora do intervalo: {index} (total {len(entries)})")
    old = entries[index]

    with open(qpck_path, 'r+b') as f:
        f.seek(0, os.SEEK_END)
        new_offset = f.tell()
        f.write(new_data)
        row = QPCK_HEADER_SIZE + index * QPCK_ENTRY_SIZE
        f.seek(row)
        f.write(struct.pack('<qQi', new_offset, old.hash, len(new_data)))

    return {
        'index': index,
        'old_offset': old.offset,
        'old_size': old.size,
        'new_offset': new_offset,
        'new_size': len(new_data),
    }


def restore_entry(qpck_path: str, index: int, offset: int, size: int, file_hash: int) -> None:
    """Point an entry's table row back at its original bytes (undo of patch_entry)."""
    with open(qpck_path, 'r+b') as f:
        f.seek(QPCK_HEADER_SIZE + index * QPCK_ENTRY_SIZE)
        f.write(struct.pack('<qQi', offset, file_hash, size))


def build_qpck(folder_path: str, output_qpck_path: str, progress_cb=None) -> dict:
    """
    Rebuild a .qpck from a folder previously produced by extract_all
    (same filenames, some possibly overwritten with translated content).
    Full rebuild, offsets recalculated sequentially — mirrors qpckEater's
    -c mode.
    """
    if not os.path.isdir(folder_path):
        raise FileNotFoundError(f"Pasta não encontrada: {folder_path}")

    # Filter by the extracted-file naming convention before touching the
    # filesystem at all. Doing the isfile() check first would stat every
    # entry, including unrelated things that might live in the folder (or,
    # if the wrong path was given, OS reparse points like the Windows
    # "Music"/"Documents" library junctions) — those can raise
    # PermissionError on stat and crash the whole build for one bad entry.
    candidates = sorted(
        f for f in os.listdir(folder_path)
        if parse_hash_from_filename(f) is not None
    )
    if not candidates:
        raise ValueError(
            f"Nenhum arquivo no padrão NNNNNNNN_HASH... encontrado em {folder_path}. "
            "Confira se essa é mesmo a pasta gerada por 'Extrair de .qpck'."
        )

    filenames = [f for f in candidates if os.path.isfile(os.path.join(folder_path, f))]

    items = []
    offset = QPCK_HEADER_SIZE + len(filenames) * QPCK_ENTRY_SIZE
    for filename in filenames:
        file_hash = parse_hash_from_filename(filename)
        full_path = os.path.join(folder_path, filename)
        size = os.path.getsize(full_path)
        items.append({'path': full_path, 'hash': file_hash, 'size': size, 'offset': offset})
        offset += size

    total = len(items)
    with open(output_qpck_path, 'wb') as out:
        out.write(struct.pack('<ii', QPCK_MAGIC, total))
        for item in items:
            out.write(struct.pack('<qQi', item['offset'], item['hash'], item['size']))

        for i, item in enumerate(items):
            with open(item['path'], 'rb') as src:
                while True:
                    chunk = src.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    out.write(chunk)
            if progress_cb:
                progress_cb(i + 1, total)

    return {
        'output_path': output_qpck_path,
        'file_count': total,
        'total_size': offset,
    }
