"""
Reuse translations from another game's database (GER -> GE2RB): every string
whose English text is IDENTICAL to one already translated there gets that
translation, in the same group (bin / data / exe — the same English line can
need different wording or line breaks in different containers, see
db.SOURCES). When the source has several translations for one English text,
the most frequent one wins.

Copied rows get origin='reuso' so they can be told apart from human work, and
files stay "not reviewed": nothing reaches the game before a person reads it.

Kinds are opt-in because each has its own safety limits:
  exe_str, pres_tr2, data_tr2  — checked here (format tokens) / at export
  kst   — NOT copied unless its length limits are known (see kst_limits)
"""
import collections
import sqlite3

import db
import exe_text

GROUP = {'pres_tr2': 'bin', 'kst': 'bin', 'pstr': 'bin', 'data_tr2': 'data', 'exe_str': 'exe'}
ORIGIN = 'reuso'


def _source_table(source_db: str, kinds) -> dict:
    """{group: {original: most_common_translation}} from the source database."""
    src = sqlite3.connect(source_db)
    counts = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    marks = ','.join('?' * len(kinds))
    for kind, original, translated in src.execute(
            f"""SELECT f.file_kind, s.original, s.translated FROM strings s
                JOIN files f ON f.id = s.file_id
                WHERE s.translated != '' AND s.original != '' AND f.file_kind IN ({marks})""",
            tuple(kinds)):
        counts[GROUP[kind]][original][translated] += 1
    src.close()
    return {g: {o: c.most_common(1)[0][0] for o, c in d.items()} for g, d in counts.items()}


def reuse(source_db: str, kinds, extra_check=None, kst_limits_file: str = None) -> dict:
    """Copy translations into the current database (db.DB_PATH). `extra_check`
    is {kind: fn(original, translated) -> list of problems}; a string with
    problems is skipped. Returns {kind: {'copied': n, 'skipped': n}}."""
    extra_check = extra_check or {}
    limits = {}
    if 'kst' in kinds:
        if not kst_limits_file:
            raise ValueError('kst só é copiado com o limites.json do jogo (kst-limits)')
        import json
        with open(kst_limits_file, encoding='utf-8') as f:
            limits = json.load(f)
    table = _source_table(source_db, kinds)
    result = {}
    with db.get_conn() as conn:
        for kind in kinds:
            rows = conn.execute(
                """SELECT s.id, s.file_id, s.original, s.string_index, f.filename FROM strings s JOIN files f ON f.id = s.file_id
                   WHERE f.file_kind = ? AND s.original != '' AND (s.translated IS NULL OR s.translated = '')""",
                (kind,)).fetchall()
            known = table.get(GROUP[kind], {})
            copied = skipped = 0
            touched = set()
            check = extra_check.get(kind)
            for r in rows:
                t = known.get(r['original'])
                if not t:
                    continue
                if check and check(r['original'], t):
                    skipped += 1
                    continue
                if kind == 'kst':        # buffer fixo do jogo: não passar do limite (ver kst_limits)
                    lim = limits.get(r['filename'], [])
                    i = r['string_index']
                    if i >= len(lim) or lim[i] is None or len(t.encode('utf-8')) + 1 > lim[i]:
                        skipped += 1
                        continue
                conn.execute("UPDATE strings SET translated=?, origin=?, updated_at=datetime('now') WHERE id=?",
                             (t, ORIGIN, r['id']))
                touched.add(r['file_id'])
                copied += 1
            for fid in touched:
                db._update_translated_count(conn, fid)
                conn.execute("UPDATE files SET reviewed=0 WHERE id=?", (fid,))
            result[kind] = {'copied': copied, 'skipped': skipped, 'files': len(touched)}
    return result


DEFAULT_CHECKS = {'exe_str': exe_text.check_translation}
