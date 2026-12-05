"""
The handful of tables the game reads directly out of data.qpck (not through
the bin.qpck/.pres pipeline) — item/weapon catalog entries and the in-game
encyclopedia. Confirmed by diff'ing the Chinese mod's data.qpck against the
original: exactly 3 .tr2 entries differ in size, all of this shape.

Unlike bin.qpck's locale tables, entries here carry no language tag in their
own metadata — data.qpck just has one raw .tr2 per language, back to back,
identified only by content. _looks_english() picks out the English copy of
each table.
"""
import os

import qpck_archive
from tr2_parser import parse_tr2

MIN_SAMPLE_LEN = 25  # only prose-length strings go into the language sample


import re

_CJK_RE = re.compile(
    r'[぀-ヿ㐀-䶿一-鿿가-힯]'  # kana, CJK ideographs, hangul
)


def _looks_english(strings_data: list) -> bool:
    """A plain language check on the table's first strings in file order
    fails here: norn_topic/showpiece open with short proper nouns ('Kanon
    Daiba', 'R&D') that get misclassified with high confidence. Sampling only
    long strings mostly fixes that, except showpiece keeps song titles
    ('No Way Back -Out of My Way-') untranslated in every language — a handful
    of those can dominate a small sample and read as English even in the
    Chinese file. Two independent checks instead of one:
      1. CJK ideograph density over a LARGE sample — cheap and decisive
         whenever the table is in an Asian language, song titles or not.
      2. langdetect on the same sample, for non-CJK languages (FR/DE/ES/RU).
    """
    from langdetect import detect_langs, DetectorFactory, LangDetectException
    DetectorFactory.seed = 0

    long_strings = [s['original'] for s in strings_data if len(s.get('original', '')) >= MIN_SAMPLE_LEN]
    sample = ' '.join(long_strings[:60])[:4000]
    if len(sample) < 40:
        return True  # not enough signal either way; don't block on it

    cjk = len(_CJK_RE.findall(sample))
    if cjk / len(sample) > 0.05:
        return False

    try:
        candidates = detect_langs(sample)
    except LangDetectException:
        return True
    return bool(candidates) and candidates[0].lang == 'en' and candidates[0].prob >= 0.5

# name_field values the game actually loads from data.qpck. Kept short and
# explicit rather than importing every .tr2 in the container — most of the
# 27,771 entries are per-mission/per-enemy source tables that data.qpck-editing
# never affects at runtime (see INVESTIGACAO_TEXTO_RUNTIME.md).
# src_voiceevent_text: legendas das falas de voz do GE2RB (os .pstr/.pres só guardam o id).
# source_code_musennpc: falas de rádio dos companheiros (ex.: ao fim da missão);
# karma: descrições das melhorias de arma. Ambas também só do GE2RB.
TARGET_TABLES = {'norn_topic', 'showpiece', 'src_voiceevent_text', 'source_code_musennpc', 'karma'}


def find_english_tables(qpck_path: str, progress_cb=None) -> list:
    """Scan data.qpck for TARGET_TABLES entries and return the English copy
    of each distinct table. A table can repeat (norn_topic ships as two
    near-identical files), so results are keyed by hash, not by name."""
    entries = qpck_archive.read_index(qpck_path)
    found = []
    with open(qpck_path, 'rb') as f:
        for i, e in enumerate(entries):
            f.seek(e.offset)
            if f.read(4) != b'.tr2':
                if progress_cb:
                    progress_cb(i + 1, len(entries))
                continue
            f.seek(e.offset)
            data = f.read(e.size)
            tmp_name = f'{e.index + 1:08d}_{e.hash:016X}.tr2'
            try:
                parsed = _parse_bytes(data, tmp_name)
            except Exception:
                if progress_cb:
                    progress_cb(i + 1, len(entries))
                continue
            if parsed['metadata']['name_field'] in TARGET_TABLES and parsed['strings']:
                if _looks_english(parsed['strings']):
                    found.append({'index': e.index, 'hash': e.hash,
                                  'name_field': parsed['metadata']['name_field'],
                                  'string_count': parsed['metadata']['string_count']})
            if progress_cb:
                progress_cb(i + 1, len(entries))
    return found


def _parse_bytes(data: bytes, tmp_name: str) -> dict:
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), tmp_name)
    with open(tmp, 'wb') as f:
        f.write(data)
    try:
        return parse_tr2(tmp)
    finally:
        os.unlink(tmp)


def extract(qpck_path: str, out_dir: str, progress_cb=None) -> dict:
    """Write one .tr2 per English table found, plus a manifest recording each
    one's qpck index (data.qpck stores them uncompressed, so applying back is
    a direct patch — no BLZ4/.pres involved)."""
    import json
    os.makedirs(out_dir, exist_ok=True)
    tables = find_english_tables(qpck_path, progress_cb=progress_cb)

    entries = qpck_archive.read_index(qpck_path)
    manifest = {}
    with open(qpck_path, 'rb') as f:
        for t in tables:
            e = entries[t['index']]
            f.seek(e.offset)
            data = f.read(e.size)
            key = f"{t['name_field']}_{t['hash']:016X}"
            filename = key + '.tr2'
            with open(os.path.join(out_dir, filename), 'wb') as out:
                out.write(data)
            manifest[key] = {'file': filename, 'qpck_index': t['index'],
                             'name_field': t['name_field'], 'hash': t['hash']}

    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump({'files': manifest}, f, ensure_ascii=False, indent=1)
    return {'tables': len(manifest)}


def load_manifest(out_dir: str) -> dict:
    import json
    with open(os.path.join(out_dir, 'manifest.json'), encoding='utf-8') as f:
        return json.load(f)['files']


def apply(qpck_path: str, out_dir: str, keys=None, progress_cb=None) -> dict:
    """Patch translated tables straight back into data.qpck. These entries
    are plain .tr2 (no BLZ4 wrapper) already translated in out_dir, so this
    only needs qpck_archive.patch_entries — no container relocation."""
    from validators import check_structure, verify_roundtrip

    manifest = load_manifest(out_dir)
    selected = {k: v for k, v in manifest.items() if keys is None or k in keys}

    patches, rejected = {}, []
    total = len(selected)
    for i, (key, info) in enumerate(selected.items()):
        path = os.path.join(out_dir, info['file'])
        issues = check_structure(path) + verify_roundtrip(path)
        if issues:
            rejected.append(f"{key}: {issues[0]}")
        else:
            with open(path, 'rb') as f:
                patches[info['qpck_index']] = f.read()
        if progress_cb:
            progress_cb(i + 1, total)

    undo = qpck_archive.patch_entries(qpck_path, patches) if patches else {}
    return {'files': len(patches), 'rejected': rejected, 'undo': undo}


UNDO_NAME = 'undo_data.json'


def apply_from_db(qpck_path: str, out_dir: str, require_review: bool = True,
                  progress_cb=None) -> dict:
    """Write the database's translations of the data.qpck tables back into
    data.qpck — the data.qpck counterpart of the web UI's bin.qpck apply.

    Same review gate as bin.qpck: a translated table that isn't marked
    reviewed is reported in 'pending' and left alone. Archived tables still
    count — archiving only hides a file from the list. The translated .tr2 is
    built in a temp folder, so out_dir keeps the pristine English copies the
    next run injects from.

    undo_data.json is merged rather than overwritten, keeping the oldest
    entry per index: those always point at the untouched original bytes
    (patch_entries only appends), so one revert undoes every apply so far.
    """
    import json
    import tempfile
    import db
    from tr2_injector import inject_tr2
    from validators import check_structure, verify_roundtrip

    manifest = load_manifest(out_dir)
    files, _ = db.get_files(page=1, per_page=999999, file_kind='data_tr2', include_archived=True)
    by_name = {f['filename']: f for f in files}

    patches, rejected, pending = {}, [], []
    total = len(manifest)
    with tempfile.TemporaryDirectory() as tmp:
        for i, (key, info) in enumerate(manifest.items()):
            finfo = by_name.get(info['file'])
            if progress_cb:
                progress_cb(i + 1, total)
            if not finfo or not finfo['translated_count']:
                continue
            if require_review and not finfo['reviewed']:
                pending.append(finfo['filename'])
                continue
            src = os.path.join(out_dir, info['file'])
            out = os.path.join(tmp, info['file'])
            try:
                translated = {s['string_index']: s['translated']
                              for s in db.get_file_strings(finfo['id'])}
                orig = parse_tr2(src)
                json_path = os.path.join(tmp, key + '.json')
                with open(json_path, 'w', encoding='utf-8') as jf:
                    json.dump({'metadata': orig['metadata'],
                               'strings': [{**s, 'translated': translated.get(s['id'], '')}
                                           for s in orig['strings']]}, jf, ensure_ascii=False)
                inject_tr2(json_path, src, out)
                issues = check_structure(out) + verify_roundtrip(out)
            except Exception as e:
                issues = [str(e)]
            if issues:
                rejected.append(f"{info['file']}: {issues[0]}")
                continue
            with open(out, 'rb') as f:
                patches[info['qpck_index']] = f.read()

    if not patches:
        return {'files': 0, 'rejected': rejected, 'pending': pending, 'undo_path': None}

    undo = {str(k): v for k, v in qpck_archive.patch_entries(qpck_path, patches).items()}
    undo_path = os.path.join(out_dir, UNDO_NAME)
    if os.path.exists(undo_path):
        with open(undo_path, encoding='utf-8') as f:
            undo.update(json.load(f))  # older entries win
    with open(undo_path, 'w', encoding='utf-8') as f:
        json.dump(undo, f)
    return {'files': len(patches), 'rejected': rejected, 'pending': pending, 'undo_path': undo_path}
