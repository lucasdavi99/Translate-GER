"""
Bridge between bin.qpck and the `kst1` tables inside its .pres containers
(mission names/descriptions). Same container layout as pres_archive:

    bin.qpck  ->  .pres container  ->  language block (0 = en)  ->  BLZ4  ->  .kst

Extraction writes the English .kst of every table kst_parser can read plus a
manifest with every occurrence; apply() writes ready .kst files back into
those occurrences. The text <-> .kst step (build_translated) is separate so
the same code serves the CLI, the mod exporter and the installer.
"""
import json
import os

import blz4
import qpck_archive
from kst_parser import parse_kst, build_kst
from pres_parser import parse_pres, entry_payload
from pres_writer import replace_payload

MANIFEST_NAME = 'manifest.json'
KST_NAME = 'kst'


def _is_kst_entry(entry: dict) -> bool:
    return len(entry['names']) > 1 and entry['names'][1] == KST_NAME


def extract(qpck_path: str, out_dir: str, country: int = 0, progress_cb=None) -> dict:
    """Write <key>.kst (English) for every readable .kst table and return
    {'tables': n, 'occurrences': n, 'skipped': [keys without text]}."""
    os.makedirs(out_dir, exist_ok=True)
    manifest, skipped = {}, set()
    entries = qpck_archive.read_index(qpck_path)
    with open(qpck_path, 'rb') as f:
        for e in entries:
            if progress_cb:
                progress_cb(e.index + 1, len(entries))
            f.seek(e.offset)
            if f.read(4) != b'Pres':
                continue
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                parsed = parse_pres(blob)
            except Exception:
                continue
            if country >= len(parsed['countries']):
                continue
            for s in parsed['countries'][country]['sets']:
                for i, entry in enumerate(s['entries']):
                    if not _is_kst_entry(entry):
                        continue
                    key = entry['names'][0]
                    payload = entry_payload(blob, entry)
                    try:
                        raw = blz4.unpack(payload) if blz4.is_blz4(payload) else payload
                        parse_kst(raw)
                    except Exception:
                        skipped.add(key)
                        continue
                    occ = {'qpck_index': e.index, 'country': country, 'set': s['set_index'],
                           'entry_index': i}
                    if key in manifest:
                        manifest[key]['occurrences'].append(occ)
                        continue
                    with open(os.path.join(out_dir, key + '.kst'), 'wb') as out:
                        out.write(raw)
                    manifest[key] = {'file': key + '.kst', 'locale_path': entry['names'][-1],
                                     'size': len(raw), 'occurrences': [occ]}
    with open(os.path.join(out_dir, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'files': manifest}, f, ensure_ascii=False, indent=1)
    return {'tables': len(manifest), 'occurrences': sum(len(m['occurrences']) for m in manifest.values()),
            'skipped': sorted(skipped - set(manifest))}


# Tables that exist only as stand-alone bin.qpck entries (no .pres twin to match by
# content). English entry located by its text: mission = "Devil's Tail", mission
# names...; names = the global name table ("Tiger Sword: Queen", "Sakuya"...);
# article = item/equipment names, one row per article, name in column 10 ("Restore Pill").
def _extra_standalone() -> dict:
    import game_profile
    return game_profile.get()['kst_standalone']


def add_standalone(qpck_path: str, en_dir: str, extras=None) -> dict:
    """The game loads each .kst from a stand-alone top-level BLZ4 entry; the copy
    inside the .pres is not what it reads. Find those entries (byte-identical to
    the English .kst already in en_dir) and record them as occurrences, and add
    the `extras` tables that have no .pres twin. Run against an UNPATCHED
    bin.qpck: stand-alone entries are only untouched English there."""
    import hashlib
    extras = _extra_standalone() if extras is None else extras
    manifest = load_manifest(en_dir)
    by_md5 = {}
    for key, info in manifest.items():
        with open(os.path.join(en_dir, info['file']), 'rb') as f:
            by_md5[hashlib.md5(f.read()).hexdigest()] = key
    entries = qpck_archive.read_index(qpck_path)
    found = {}
    with open(qpck_path, 'rb') as f:
        for e in entries:
            f.seek(e.offset)
            data = f.read(e.size)
            if data[:4] != b'blz4':
                continue
            try:
                raw = blz4.unpack(data)
            except Exception:
                continue
            if raw[:4] != b'kst1':
                continue
            key = by_md5.get(hashlib.md5(raw).hexdigest())
            if key:
                found.setdefault(key, []).append(e.index)
            else:
                for name, idx in extras.items():
                    if e.index == idx:
                        path = os.path.join(en_dir, name + '.kst')
                        if not os.path.exists(path):   # never overwrite the saved English
                            with open(path, 'wb') as out:
                                out.write(raw)
                        if name not in manifest:   # keep the .pres occurrences of tables that have a twin
                            manifest[name] = {'file': name + '.kst', 'locale_path': f'stand-alone entry {idx}',
                                              'size': len(raw), 'occurrences': []}
                        found.setdefault(name, []).append(e.index)
    for key, idxs in found.items():
        occ = [o for o in manifest[key]['occurrences'] if not o.get('standalone')]
        occ += [{'qpck_index': i, 'standalone': True} for i in idxs]
        manifest[key]['occurrences'] = occ
    with open(os.path.join(en_dir, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'files': manifest}, f, ensure_ascii=False, indent=1)
    return {k: v for k, v in found.items()}


def load_manifest(folder: str) -> dict:
    with open(os.path.join(folder, MANIFEST_NAME), encoding='utf-8') as f:
        return json.load(f)['files']


def build_translated(src_path: str, translated_by_index: dict) -> bytes:
    """English .kst -> .kst with the translated text. A missing or empty
    translation keeps the English string. Strings are keyed by their position
    in the pool, the same string_index the database stores."""
    with open(src_path, 'rb') as f:
        data = f.read()
    parsed = parse_kst(data)
    # Valores numéricos que por acaso coincidem com o início de uma string
    # parecem ponteiros para o parser; reescrevê-los corrompe dados da tabela
    # (no GE2RB, 33 campos do names.kst deixavam o personagem novo sem arma).
    fake = _fake_refs(os.path.dirname(src_path), os.path.basename(src_path))
    if fake:
        for s in parsed['strings']:
            s['refs'] = [r for r in s['refs'] if r not in fake]
    texts = [translated_by_index.get(i) or s['text'] for i, s in enumerate(parsed['strings'])]
    out = build_kst(data, parsed, texts)
    reparsed = parse_kst(out)
    if [s['text'] for s in reparsed['strings']] != texts:
        raise ValueError('kst reconstruído não confere com o texto pedido')
    for r in fake:
        if out[r:r + 4] != data[r:r + 4]:
            raise ValueError(f'campo numérico em 0x{r:x} foi alterado')
    return out


FAKE_REFS_NAME = 'ponteiros_falsos.json'


def _fake_refs(src_dir: str, filename: str) -> set:
    """Offsets que o parser toma por ponteiro mas são dados: o valor é o mesmo
    em todos os idiomas e não aponta para string nos outros. Lista gerada
    comparando com as tabelas dos outros 5 idiomas (ver ponteiros_falsos.json)."""
    path = os.path.join(src_dir, FAKE_REFS_NAME)
    if not os.path.exists(path):
        return set()
    with open(path, encoding='utf-8') as f:
        return set(json.load(f).get(filename, []))


LIMITS_NAME = 'limites.json'


def _over_limit(src_dir: str, filename: str, strings) -> list:
    """[(index, stored_len, limit)] for translations that exceed the size of
    the game's fixed string buffer (see kst_limits). The game asserts and dies
    on opening a save when one does not fit. No limits file -> no check."""
    path = os.path.join(src_dir, LIMITS_NAME)
    if not os.path.exists(path):
        import game_profile
        if game_profile.get().get('kst_strict'):      # jogo sem limites conhecidos: não arriscar o crash
            raise ValueError(f'{LIMITS_NAME} ausente em {src_dir} (rode kst-limits)')
        return []
    with open(path, encoding='utf-8') as f:
        limits = json.load(f).get(filename, [])
    bad = []
    for r in strings:
        i, text = r['string_index'], r['translated']
        if text and i < len(limits) and limits[i] is not None:
            stored = len(text.encode('utf-8')) + 1
            if stored > limits[i]:
                bad.append((i, stored, limits[i]))
    return bad


def translated_files(src_dir: str, out_dir: str, require_review: bool = True) -> dict:
    """Build the translated .kst of every table the database has reviewed
    translations for into out_dir (plus a manifest of just those tables).
    Returns {'manifest', 'pending', 'problems'}; pending = translated but not
    yet reviewed."""
    import db
    manifest = load_manifest(src_dir)
    files, _ = db.get_files(page=1, per_page=999999, only_untranslated=False,
                            file_kind='kst', include_archived=True)
    by_name = {f['filename']: f for f in files}
    os.makedirs(out_dir, exist_ok=True)
    done, pending, problems = {}, [], []
    for key, info in manifest.items():
        finfo = by_name.get(info['file'])
        if not finfo or not finfo['translated_count']:
            continue
        if require_review and not finfo['reviewed']:
            pending.append(info['file'])
            continue
        strings = db.get_file_strings(finfo['id'])
        too_long = _over_limit(src_dir, info['file'], strings)
        if too_long:
            problems.append(f"{info['file']}: {len(too_long)} string(s) acima do limite do jogo, "
                            f"p.ex. #{too_long[0][0]} ({too_long[0][1]} > {too_long[0][2]} bytes)")
            continue
        try:
            out = build_translated(os.path.join(src_dir, info['file']),
                                   {r['string_index']: r['translated'] for r in strings})
        except Exception as exc:
            problems.append(f"{info['file']}: {exc}")
            continue
        with open(os.path.join(out_dir, info['file']), 'wb') as f:
            f.write(out)
        done[key] = info
    with open(os.path.join(out_dir, MANIFEST_NAME), 'w', encoding='utf-8') as f:
        json.dump({'files': done}, f, ensure_ascii=False, indent=1)
    return {'manifest': done, 'pending': pending, 'problems': problems}


def apply(qpck_path: str, folder: str, keys=None, progress_cb=None) -> dict:
    """Write the .kst files in `folder` (named by the manifest) into every
    recorded occurrence. Returns {'files', 'containers', 'errors', 'undo'}."""
    manifest = {k: v for k, v in load_manifest(folder).items() if keys is None or k in keys}
    by_container, errors, standalone = {}, [], {}
    for key, info in manifest.items():
        path = os.path.join(folder, info['file'])
        if not os.path.exists(path):
            continue
        with open(path, 'rb') as f:
            raw = f.read()
        try:
            parse_kst(raw)
        except Exception as exc:
            errors.append(f'{key}: {exc}')
            continue
        payload = blz4.pack(raw)
        if blz4.unpack(payload) != raw:
            errors.append(f'{key}: empacotamento BLZ4 nao confere')
            continue
        for occ in info['occurrences']:
            if occ.get('standalone'):
                standalone[occ['qpck_index']] = payload
                continue
            by_container.setdefault(occ['qpck_index'], []).append((occ, payload, len(raw), key, info))

    entries = qpck_archive.read_index(qpck_path)
    patches = {}
    with open(qpck_path, 'rb') as f:
        for n, (idx, items) in enumerate(by_container.items()):
            e = entries[idx]
            f.seek(e.offset)
            blob = f.read(e.size)
            try:
                for occ, payload, usize, key, info in items:
                    parsed = parse_pres(blob)
                    entry = parsed['countries'][occ['country']]['sets'][occ['set']]['entries'][occ['entry_index']]
                    if not _is_kst_entry(entry) or entry['names'][0] != key:
                        raise ValueError(f"{key}: entrada {occ['entry_index']} é {entry['names'][:1]}")
                    blob = replace_payload(blob, entry, payload, new_usize=usize)
                parsed = parse_pres(blob)
                for occ, payload, usize, key, info in items:
                    entry = parsed['countries'][occ['country']]['sets'][occ['set']]['entries'][occ['entry_index']]
                    if entry['csize'] != len(payload) or entry['usize'] != usize or \
                            blz4.unpack(entry_payload(blob, entry)) != blz4.unpack(payload):
                        raise ValueError(f'{key}: conteúdo divergente após a substituição')
                patches[idx] = blob
            except Exception as exc:
                errors.append(f'qpck idx {idx}: {exc}')
            if progress_cb:
                progress_cb(n + 1, len(by_container))
    patches.update(standalone)
    undo = qpck_archive.patch_entries(qpck_path, patches) if patches else {}
    return {'files': len(manifest), 'containers': len(patches), 'errors': errors, 'undo': undo}
