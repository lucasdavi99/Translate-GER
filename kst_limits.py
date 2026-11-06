"""
Per-string size limits for .kst tables, derived from the game's own languages.

The game copies each kst string into a fixed-size buffer and asserts when the
stored length (u16, NUL included) exceeds it -- a 32-byte name buffer crashed
the PT-BR mod on opening a save. Buffer sizes are not stored anywhere we can
read, but every shipped language fits, so for each *reference* (pointer slot)
the longest string any other language stores there is a safe upper bound.
All languages share the same table layout, so slot N means the same field.
"""
import os
import struct
import tempfile

import kst_archive
from kst_parser import parse_kst

LANGUAGES = range(6)  # bin.qpck language blocks; 0 = English

# Pointer slots per table row (4 bytes each). Rows repeat every STRIDE slots, so
# slot % STRIDE identifies the column; a column shares one buffer size, so its
# limit is the longest string any language stores in it. article_ex is one flat
# pointer array with no row structure we could identify: it keeps a per-slot limit.
STRIDE = {
    'skill.kst': 10,
    'skill_effect.kst': 7,
    'article.kst': 19,       # one row per article, 19 pointer slots; name in column 10
}
# Mission tables: rows are 74/75 slots apart (no fixed stride), but each row's
# strings are one run of consecutive non-empty slots -- the column is the
# position inside that run.
RUNS = {'mission.kst', 'mission_trial.kst'}


# Tables with no .pres twin per language: the other languages are stand-alone
# bin.qpck entries, found by content (FR, ES, IT, RU, DE mission tables).
EXTRA_TWINS = {
    'mission.kst': [56518, 61767, 88517, 24789, 41449],
    'names.kst': [9160, 15464, 56793, 42611, 53037],   # ES, IT, FR, DE, RU name tables
    'article.kst': [11123, 24043, 17240, 71448, 86640],  # ES, IT, FR, DE, RU item tables
}


def _twins() -> dict:
    import game_profile
    return game_profile.get().get('kst_twins') or EXTRA_TWINS


def _strict() -> bool:
    import game_profile
    return bool(game_profile.get().get('kst_strict'))


def _read_standalone(bin_qpck: str, index: int) -> bytes:
    import blz4
    e = kst_archive.qpck_archive.read_index(bin_qpck)[index]
    with open(bin_qpck, 'rb') as f:
        f.seek(e.offset)
        return blz4.unpack(f.read(e.size))


def _string_len_at(data: bytes, ptr: int):
    if 0 < ptr <= len(data) - 2:
        n = struct.unpack_from('<H', data, ptr)[0]
        if 0 < n and ptr + 2 + n <= len(data):
            return n
    return None


def compute_limits(bin_qpck: str, en_dir: str, other_dirs=None) -> dict:
    """{table: [limit per English pool string, in stored length incl. NUL]}.
    `en_dir` holds the untouched English .kst files (kst_en/); the other
    languages are read from `bin_qpck` (or from `other_dirs`, {lang: folder})."""
    manifest = kst_archive.load_manifest(en_dir)
    if other_dirs is None:
        other_dirs = {}
        for lang in LANGUAGES:
            if lang == 0:
                continue
            d = tempfile.mkdtemp(prefix=f'kst_lang{lang}_')
            kst_archive.extract(bin_qpck, d, country=lang)
            other_dirs[lang] = d

    limits = {}
    for key, info in manifest.items():
        en = open(os.path.join(en_dir, info['file']), 'rb').read()
        parsed = parse_kst(en)
        others = []
        for lang, d in other_dirs.items():
            path = os.path.join(d, info['file'])
            if os.path.exists(path):
                others.append(open(path, 'rb').read())
        for idx in _twins().get(info['file'], []):
            others.append(_read_standalone(bin_qpck, idx))
        stride = None if _strict() else STRIDE.get(info['file'])
        first = min(r for s in parsed['strings'] for r in s['refs'])

        def slot_lens(ref):
            lens = []
            n = _string_len_at(en, struct.unpack_from('<I', en, ref)[0])
            if n:
                lens.append(n)
            for data in others:
                if ref + 4 <= len(data):
                    m = _string_len_at(data, struct.unpack_from('<I', data, ref)[0])
                    if m:
                        lens.append(m)
            return lens

        run_col = {}
        if info['file'] in RUNS and not _strict():
            empty = {x['offset'] for x in parsed['strings'] if x['text'] == ''}
            slots = sorted(r for x in parsed['strings'] if x['offset'] not in empty for r in x['refs'])
            k = 0
            for j, r in enumerate(slots):
                k = k + 1 if j and r - slots[j - 1] == 4 else 0
                run_col[r] = k
            stride = None

        col_max = {}
        if run_col:
            for r, c in run_col.items():
                lens = slot_lens(r)
                if lens:
                    col_max[c] = max(col_max.get(c, 0), max(lens))
        elif stride:
            for s in parsed['strings']:
                for ref in s['refs']:
                    c = ((ref - first) // 4) % stride
                    lens = slot_lens(ref)
                    if lens:
                        col_max[c] = max(col_max.get(c, 0), max(lens))

        out = []
        for s in parsed['strings']:
            best = None
            for ref in s['refs']:
                if run_col:
                    cap = col_max.get(run_col.get(ref))
                    if cap:
                        best = cap if best is None else min(best, cap)
                    continue
                if stride:
                    cap = col_max.get(((ref - first) // 4) % stride)
                    if cap:
                        best = cap if best is None else min(best, cap)
                    continue
                lens = []
                n = _string_len_at(en, struct.unpack_from('<I', en, ref)[0])
                if n:
                    lens.append(n)
                for data in others:
                    if ref + 4 <= len(data):
                        m = _string_len_at(data, struct.unpack_from('<I', data, ref)[0])
                        if m:
                            lens.append(m)
                if lens:
                    cap = max(lens)
                    best = cap if best is None else min(best, cap)
            out.append(best)
        limits[info['file']] = out
    return limits


def violations(limits: dict, translations: dict, parsed_en: dict) -> list:
    """translations: {file: {index: text}}. Returns [(file, index, stored_len,
    limit, text)] for every string that would not fit."""
    bad = []
    for fn, tr in translations.items():
        lim = limits.get(fn, [])
        for i, text in tr.items():
            i = int(i)
            if i < len(lim) and lim[i] is not None:
                stored = len(text.encode('utf-8')) + 1
                if stored > lim[i]:
                    bad.append((fn, i, stored, lim[i], text))
    return bad
