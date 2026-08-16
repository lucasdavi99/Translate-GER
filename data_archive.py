"""
The handful of tables the game reads directly out of data.qpck (not through
the bin.qpck/.pres pipeline) — item/weapon catalog entries and the in-game
encyclopedia. Confirmed by diff'ing the Chinese mod's data.qpck against the
original: exactly 3 .tr2 entries differ in size, all of this shape.

Unlike bin.qpck's locale tables, entries here carry no language tag in their
own metadata — data.qpck just has one raw .tr2 per language, back to back,
identified only by content. lang_detect (already used elsewhere for import
filtering) picks out the English copy of each table.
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
    """lang_detect.is_english() samples the table's first strings in file
    order, but norn_topic/showpiece open with short proper nouns ('Kanon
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
TARGET_TABLES = {'norn_topic', 'showpiece'}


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
    are plain .tr2 (no BLZ4 wrapper), so this only needs tr2_injector +
    qpck_archive.patch_entries — no container relocation."""
    from tr2_injector import inject_tr2
    from validators import check_structure, verify_roundtrip
    import tempfile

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
