"""
Textures with baked-in English text that live INSIDE a .pres container (God
Eater 2 Rage Burst). Unlike GER's stand-alone texture entries
(texture_tool.KNOWN), here the payload is an entry of the container's English
block: a `.gnf` whose payload is the same BLZ4 [u32 layers][u32 size][DDS]
as texture_tool handles. Replacing it is a payload swap through
pres_writer.replace_payload, the same path the .tr2 tables use.

Which textures: game_profile.PROFILES[game]['pres_textures'] — each spec names
the container (bin.qpck index), set, entry index and the locale path the entry
must carry, so a different game build fails loudly instead of overwriting
some other entry.
"""
import hashlib
import json
import os

import blz4
import game_profile
import qpck_archive
import texture_tool
from pres_parser import parse_pres, entry_payload
from pres_writer import replace_payload

COUNTRY = 0   # English block


def specs() -> list:
    return game_profile.get().get('pres_textures', [])


def spec_by_key(key: str) -> dict:
    for s in specs():
        if s['key'] == key:
            return s
    raise KeyError(f"Textura {key!r} não está no perfil do jogo ({', '.join(s['key'] for s in specs())})")


def _entry(parsed: dict, spec: dict) -> dict:
    sets = parsed['countries'][COUNTRY]['sets']
    entry = next(s for s in sets if s['set_index'] == spec['set'])['entries'][spec['entry_index']]
    if not entry['names'][-1].endswith(spec['path']):
        raise ValueError(f"{spec['key']}: a entrada {spec['entry_index']} é {entry['names'][:1]}, "
                         f"não {spec['path']} (versão diferente do jogo?)")
    return entry


def _read_container(f, entries, spec):
    e = entries[spec['qpck_index']]
    f.seek(e.offset)
    return e, f.read(e.size)


def _dds_header_hash(dds: bytes) -> str:
    return hashlib.sha256(dds[:texture_tool.DDS_HEADER_SIZE]).hexdigest()


def export_png(qpck_path: str, key: str, png_path: str) -> dict:
    from PIL import Image
    import io
    spec = spec_by_key(key)
    entries = qpck_archive.read_index(qpck_path)
    with open(qpck_path, 'rb') as f:
        _, blob = _read_container(f, entries, spec)
    entry = _entry(parse_pres(blob), spec)
    _, dds = texture_tool.split_texture(blz4.unpack(entry_payload(blob, entry)))
    im = Image.open(io.BytesIO(dds))
    im.load()
    im.convert('RGBA').save(png_path)
    return texture_tool.dds_info(dds)


def build_for_mod(qpck_path: str, png_dir: str, out_dir: str, bin_index) -> dict:
    """Write <key>.blz4 + manifest.json for every spec that has a
    <key>_ptbr.png in png_dir. Returns the manifest."""
    os.makedirs(out_dir, exist_ok=True)
    manifest = {}
    with open(qpck_path, 'rb') as f:
        for spec in specs():
            png = os.path.join(png_dir, f"{spec['key']}_ptbr.png")
            if not os.path.exists(png):
                continue
            e, blob = _read_container(f, bin_index, spec)
            entry = _entry(parse_pres(blob), spec)
            payload = entry_payload(blob, entry)
            new_payload = texture_tool.build_entry(payload, png)
            _, old_dds = texture_tool.split_texture(blz4.unpack(payload))
            name = f"{spec['key']}.blz4"
            with open(os.path.join(out_dir, name), 'wb') as out:
                out.write(new_payload)
            manifest[spec['key']] = {
                'file': name, 'descricao': spec['desc'], 'qpck_index': spec['qpck_index'],
                'hash': e.hash, 'set': spec['set'], 'entry_index': spec['entry_index'],
                'path': spec['path'], 'usize': len(blz4.unpack(new_payload)),
                'dds_header_sha256': _dds_header_hash(old_dds),
            }
    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    return manifest


def apply(qpck_path: str, mod_dir: str, manifest: dict, by_hash: dict = None, dry_run: bool = False) -> dict:
    """Swap the textures into qpck_path. `by_hash` ({container hash: index}) is
    for bin_patch.qpck, whose indices differ: only containers present there are
    patched. Returns {'files', 'containers', 'errors', 'undo'}."""
    entries = qpck_archive.read_index(qpck_path)
    groups = {}
    for key, info in manifest.items():
        if by_hash is None:
            idx = info['qpck_index']
        elif info['hash'] in by_hash:
            idx = by_hash[info['hash']]
        else:
            continue
        groups.setdefault(idx, []).append((key, info))

    patches, errors, files = {}, [], 0
    with open(qpck_path, 'rb') as f:
        for idx, items in groups.items():
            e = entries[idx]
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                for key, info in items:
                    spec = {'key': key, 'set': info['set'], 'entry_index': info['entry_index'],
                            'path': info['path']}
                    entry = _entry(parse_pres(blob), spec)
                    _, dds = texture_tool.split_texture(blz4.unpack(entry_payload(blob, entry)))
                    if _dds_header_hash(dds) != info['dds_header_sha256']:
                        raise ValueError(f'{key}: textura diferente da esperada')
                    with open(os.path.join(mod_dir, info['file']), 'rb') as pf:
                        payload = pf.read()
                    blob = replace_payload(blob, entry, payload, new_usize=info['usize'])
                    check = _entry(parse_pres(blob), spec)
                    if check['csize'] != len(payload) or check['usize'] != info['usize'] \
                            or entry_payload(blob, check) != payload:
                        raise ValueError(f'{key}: verificação pós-troca falhou')
                    files += 1
                patches[idx] = blob
            except Exception as exc:
                errors.append(f'qpck idx {idx}: {exc}')
    undo = qpck_archive.patch_entries(qpck_path, patches) if patches and not dry_run else {}
    return {'files': files, 'containers': len(patches), 'errors': errors, 'undo': undo}
