"""
Textures with baked-in text (title menu, options menu, ...) stored as
standalone entries of bin.qpck.

Besides the .pres containers, bin.qpck holds ~22k top-level entries that are
just a BLZ4-compressed texture. The .pres containers only list those textures
by name as "virtual" entries (type 0xB, no payload); the payload is this
top-level entry. Each one decompresses to:

    u32 1            (layer count)
    u32 dds_size
    DDS file         (DXT5, full mip chain)

The title screen menu, for example, is entry 18575 ("Title_Menu_Text",
1024x768): every item of the main menu is a rectangle cut out of that image
by m001_Title/ssa/pc/ps4_en/Ssa_MainMenu_Category_Main.ssq.

Editing flow: tex-export → edit the PNG (same size) → tex-import. The import
keeps the original DDS header and rebuilds every mip level from the PNG, so
the game sees a texture of exactly the same shape. Writes go through
qpck_archive.patch_entries (appends the new payload, repoints the index) and
the original offsets are saved to an undo file for tex-revert.
"""
import io
import json
import os
import struct

import blz4
import qpck_archive

DDS_MAGIC = b'DDS '
DDS_HEADER_SIZE = 128
PREFIX = struct.Struct('<II')   # layer count, dds size

# Known text textures (top-level bin.qpck index, English version).
KNOWN = {
    18575: 'Title_Menu_Text (menu principal)',
    20593: 'Options_Menu_Text (menu de opções)',
}


def read_entry(qpck_path: str, index: int) -> bytes:
    entries = qpck_archive.read_index(qpck_path)
    if not 0 <= index < len(entries):
        raise IndexError(f'Índice fora do intervalo: {index}')
    e = entries[index]
    with open(qpck_path, 'rb') as f:
        f.seek(e.offset)
        return f.read(e.size)


def split_texture(raw: bytes):
    """(layers, dds_bytes) from a decompressed texture entry."""
    layers, size = PREFIX.unpack_from(raw, 0)
    dds = raw[PREFIX.size:PREFIX.size + size]
    if dds[:4] != DDS_MAGIC:
        raise ValueError('Entrada não é uma textura DDS')
    if layers != 1:
        raise ValueError(f'Textura com {layers} camadas não suportada')
    return layers, dds


def dds_info(dds: bytes) -> dict:
    height, width = struct.unpack_from('<II', dds, 12)
    mips = max(1, struct.unpack_from('<I', dds, 28)[0])
    fourcc = dds[84:88]
    return {'width': width, 'height': height, 'mips': mips, 'fourcc': fourcc}


def read_texture(qpck_path: str, index: int):
    payload = read_entry(qpck_path, index)
    if not blz4.is_blz4(payload):
        raise ValueError(f'Entrada {index} não é uma textura BLZ4')
    return split_texture(blz4.unpack(payload))


def export_png(qpck_path: str, index: int, png_path: str) -> dict:
    from PIL import Image
    _, dds = read_texture(qpck_path, index)
    im = Image.open(io.BytesIO(dds))
    im.load()
    im.convert('RGBA').save(png_path)
    return dds_info(dds)


def _encode_level(im) -> bytes:
    """DXT5 blocks for one mip level. Levels smaller than 4px still take a
    whole 4x4 block, so pad up to a multiple of 4 before encoding."""
    from PIL import Image
    w, h = im.size
    pw, ph = max(4, (w + 3) // 4 * 4), max(4, (h + 3) // 4 * 4)
    if (pw, ph) != (w, h):
        padded = Image.new('RGBA', (pw, ph), (0, 0, 0, 0))
        padded.paste(im, (0, 0))
        im = padded
    buf = io.BytesIO()
    im.save(buf, format='DDS', pixel_format='DXT5')
    data = buf.getvalue()[DDS_HEADER_SIZE:]
    expected = (pw // 4) * (ph // 4) * 16
    if len(data) != expected:
        raise ValueError(f'Tamanho DXT5 inesperado ({len(data)} != {expected})')
    return data


def build_dds(original_dds: bytes, png_path: str) -> bytes:
    """New DDS with the original header and every mip level re-encoded from
    the PNG, which must have the texture's exact size."""
    from PIL import Image
    info = dds_info(original_dds)
    if info['fourcc'] != b'DXT5':
        raise ValueError(f"Formato {info['fourcc']!r} não suportado (só DXT5)")
    im = Image.open(png_path).convert('RGBA')
    if im.size != (info['width'], info['height']):
        raise ValueError(f"O PNG precisa ter {info['width']}x{info['height']} "
                         f"(tem {im.size[0]}x{im.size[1]})")
    out = bytearray(original_dds[:DDS_HEADER_SIZE])
    w, h = im.size
    for _ in range(info['mips']):
        level = im if (w, h) == im.size else im.resize((w, h), Image.LANCZOS)
        out += _encode_level(level)
        w, h = max(1, w // 2), max(1, h // 2)
    if len(out) != len(original_dds):
        raise ValueError(f'DDS gerado com tamanho diferente do original '
                         f'({len(out)} != {len(original_dds)})')
    return bytes(out)


def build_entry(original_payload: bytes, png_path: str) -> bytes:
    layers, dds = split_texture(blz4.unpack(original_payload))
    new_dds = build_dds(dds, png_path)
    return blz4.pack(PREFIX.pack(layers, len(new_dds)) + new_dds)


def import_png(qpck_path: str, index: int, png_path: str, undo_path: str) -> dict:
    """Replace texture `index` in the qpck with the PNG. The first import of
    an index records its original location in `undo_path`; later imports of
    the same index keep that first record, so revert always returns to the
    game's original texture."""
    payload = read_entry(qpck_path, index)
    new_payload = build_entry(payload, png_path)

    # Round-trip check before touching the archive.
    _, check = split_texture(blz4.unpack(new_payload))
    if dds_info(check) != dds_info(split_texture(blz4.unpack(payload))[1]):
        raise ValueError('Verificação do DDS gerado falhou')

    undo = {}
    if os.path.exists(undo_path):
        with open(undo_path, encoding='utf-8') as f:
            undo = json.load(f)
    batch_undo = qpck_archive.patch_entries(qpck_path, {index: new_payload})
    for k, v in batch_undo.items():
        undo.setdefault(str(k), v)
    with open(undo_path, 'w', encoding='utf-8') as f:
        json.dump(undo, f, indent=1)
    return {'size': len(new_payload), 'undo': undo_path}


def revert(qpck_path: str, undo_path: str, index: int = None) -> int:
    with open(undo_path, encoding='utf-8') as f:
        undo = json.load(f)
    if index is not None:
        if str(index) not in undo:
            raise KeyError(f'Índice {index} não está no arquivo de undo')
        n = qpck_archive.restore_entries(qpck_path, {str(index): undo.pop(str(index))})
    else:
        n = qpck_archive.restore_entries(qpck_path, undo)
        undo = {}
    with open(undo_path, 'w', encoding='utf-8') as f:
        json.dump(undo, f, indent=1)
    return n
