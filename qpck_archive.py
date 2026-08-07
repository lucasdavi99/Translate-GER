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
