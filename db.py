import sqlite3
import os
from contextlib import contextmanager

DB_PATH = os.path.join(os.path.dirname(__file__), 'translations.db')

# Which game container each file_kind is written back to. The UI groups the
# file list by these, and a translation only propagates to identical originals
# within the same group — the same English line can need different wording
# (or different line breaks) in the NORN encyclopedia than in a bin.qpck menu.
SOURCES = {
    'bin': ('pres_tr2',),                  # bin.qpck → .pres → BLZ4 → .tr2
    'data': ('data_tr2',),                 # data.qpck (norn_topic, showpiece)
    'tr2': ('tr2',),                       # .tr2 avulso / qpck-extract
    'gecv': ('gecv_str', 'gecv_title'),    # GECV_STR.bin / GECV_TITLE.bin
    'exe': ('exe_str',),                   # GER.exe (patch direto, sem o mod chinês)
}


def source_kinds(source):
    """file_kind tuple for a source key, or None for 'all'/unknown."""
    return SOURCES.get(source)


def _kinds_of_file(conn, file_id):
    row = conn.execute("SELECT file_kind FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return None
    return next((k for k in SOURCES.values() if row['file_kind'] in k), (row['file_kind'],))


def _kind_clause(kinds, column='file_kind'):
    """(' AND col IN (?,..)', params), or ('', []) when kinds is None."""
    if not kinds:
        return '', []
    return f" AND {column} IN ({','.join('?' for _ in kinds)})", list(kinds)


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS files (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                filename    TEXT NOT NULL UNIQUE,
                filepath    TEXT NOT NULL,
                name_field  TEXT,
                encoding    TEXT,
                string_count INTEGER,
                translated_count INTEGER DEFAULT 0,
                is_translatable INTEGER DEFAULT 1,
                imported_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS strings (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                string_index INTEGER NOT NULL,
                original    TEXT NOT NULL DEFAULT '',
                translated  TEXT NOT NULL DEFAULT '',
                is_empty    INTEGER DEFAULT 0,
                updated_at  TEXT,
                UNIQUE(file_id, string_index)
            );

            CREATE INDEX IF NOT EXISTS idx_strings_file ON strings(file_id);
            CREATE INDEX IF NOT EXISTS idx_strings_translated ON strings(translated);
            CREATE INDEX IF NOT EXISTS idx_files_translatable ON files(is_translatable);
        """)
        # 'files.file_kind' / 'strings.address' / 'strings.original_zh' were
        # added later (GECV_STR.bin support) — SQLite has no "ADD COLUMN IF
        # NOT EXISTS", so existing databases need an explicit migration.
        _migrate_add_column(conn, 'files', 'file_kind', "TEXT NOT NULL DEFAULT 'tr2'")
        _migrate_add_column(conn, 'strings', 'address', "TEXT")
        _migrate_add_column(conn, 'strings', 'original_zh', "TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_strings_address ON strings(address)")

        # bin.qpck pipeline: a file's identity is its locale path inside the
        # .pres containers, and source_ref records every container it must be
        # written back to.
        _migrate_add_column(conn, 'files', 'inner_path', "TEXT")
        _migrate_add_column(conn, 'files', 'source_ref', "TEXT")
        # 'mt' marks a machine translation that nobody has reviewed yet.
        _migrate_add_column(conn, 'strings', 'origin', "TEXT")
        # Propagating a translation to every identical original is the single
        # biggest saving in this corpus (~2.5x duplication), and it needs an
        # index on the original text to stay fast over ~175k rows.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_strings_original ON strings(original)")

        # Cutscene caption timing (pres_tr2 caption_text.tr2 rows only):
        # duration_ms is the studio's authored value from Event.scr, refreshed
        # on every import like 'original'; duration_ms_override is the user's
        # manual edit and survives re-imports like 'translated' does.
        _migrate_add_column(conn, 'strings', 'duration_ms', "INTEGER")
        _migrate_add_column(conn, 'strings', 'duration_ms_override', "INTEGER")

        # Manual review gate: a file can only be exported/injected once it is
        # both 100% translated AND has been explicitly reviewed. Editing any
        # of its strings clears this flag again (see update_translation).
        _migrate_add_column(conn, 'files', 'reviewed', "INTEGER NOT NULL DEFAULT 0")

        # Archiving hides a file from the default list (and from get_stats())
        # without touching its strings/translations — unlike delete_file,
        # which is a real DELETE. Lets a batch of imports be tucked out of
        # sight before bringing in a new one, without losing any work.
        _migrate_add_column(conn, 'files', 'archived', "INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_files_archived ON files(archived)")


def _migrate_add_column(conn, table, column, decl):
    cols = [row['name'] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def upsert_file(filename, filepath, name_field, encoding, string_count, strings_data,
                 is_translatable=True, file_kind='tr2', conn=None):
    """Insert or replace a file and all its strings.

    If `conn` is given, reuses that open connection/transaction (caller commits) —
    lets batch imports avoid opening a new SQLite connection per file.
    """
    if conn is not None:
        return _upsert_file(conn, filename, filepath, name_field, encoding, string_count,
                             strings_data, is_translatable, file_kind)
    with get_conn() as conn:
        return _upsert_file(conn, filename, filepath, name_field, encoding, string_count,
                             strings_data, is_translatable, file_kind)


def _upsert_file(conn, filename, filepath, name_field, encoding, string_count, strings_data,
                  is_translatable, file_kind='tr2'):
    conn.execute("""
        INSERT INTO files (filename, filepath, name_field, encoding, string_count, is_translatable, file_kind)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(filename) DO UPDATE SET
            filepath=excluded.filepath,
            name_field=excluded.name_field,
            encoding=excluded.encoding,
            string_count=excluded.string_count,
            is_translatable=excluded.is_translatable,
            file_kind=excluded.file_kind
    """, (filename, filepath, name_field, encoding, string_count, 1 if is_translatable else 0, file_kind))

    file_id = conn.execute("SELECT id FROM files WHERE filename=?", (filename,)).fetchone()['id']

    # Upsert strings (preserve existing translations). 'address'/'original_zh'
    # are only meaningful for gecv_str/gecv_title files; 'duration_ms' only
    # for cutscene caption_text.tr2 rows — absent (None) for everything else.
    conn.executemany("""
        INSERT INTO strings (file_id, string_index, original, is_empty, address, original_zh, duration_ms)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_id, string_index) DO UPDATE SET
            original=excluded.original,
            is_empty=excluded.is_empty,
            address=excluded.address,
            original_zh=excluded.original_zh,
            duration_ms=excluded.duration_ms
    """, [
        (file_id, s['id'], s['original'], 1 if s['original'] == '' else 0,
         s.get('address'), s.get('original_zh'), s.get('duration_ms'))
        for s in strings_data
    ])

    _update_translated_count(conn, file_id)
    return file_id


def upsert_gecv_file(filename, filepath, file_kind, strings_data, conn=None):
    """Thin wrapper over upsert_file() for GECV_STR/GECV_TITLE imports:
    `strings_data` entries carry 'original' (Chinese text from the mod,
    stored as original_zh) with 'original' left blank until the harvester
    resolves the English text for that address (see apply_harvested_originals).
    `file_kind` is 'gecv_str' or 'gecv_title'."""
    prepared = [
        {'id': s['id'], 'original': '', 'address': s.get('address'), 'original_zh': s['original']}
        for s in strings_data
    ]
    return upsert_file(
        filename, filepath, name_field=file_kind, encoding='UTF-8',
        string_count=len(prepared), strings_data=prepared,
        is_translatable=True, file_kind=file_kind, conn=conn,
    )


def apply_harvested_originals(file_id, address_to_text: dict):
    """Fill in strings.original (English) for a gecv_str file from a
    harvester checkpoint, keyed by address. Never overwrites an original
    that's already set — protects manual corrections and repeated imports
    from clobbering each other."""
    updated = 0
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT string_index, address FROM strings WHERE file_id=? AND address IS NOT NULL",
            (file_id,)
        ).fetchall()
        for row in rows:
            text = address_to_text.get(row['address'])
            if not text:
                continue
            # Memory holds real newline bytes; the on-disk GECV_STR.bin
            # format (like .tr2) uses a literal '<br>' marker instead —
            # the Chinese mod's own file follows this convention, and
            # GECV_STR.dll's line-based parser needs the file's line
            # structure to stay one address per physical line.
            text = text.replace('\r\n', '<br>').replace('\n', '<br>')
            cur = conn.execute("""
                UPDATE strings SET original=?, is_empty=0
                WHERE file_id=? AND string_index=? AND (original IS NULL OR original='')
            """, (text, file_id, row['string_index']))
            updated += cur.rowcount
    return updated


def _update_translated_count(conn, file_id):
    count = conn.execute("""
        SELECT COUNT(*) FROM strings
        WHERE file_id=? AND translated != '' AND is_empty=0
    """, (file_id,)).fetchone()[0]
    conn.execute("UPDATE files SET translated_count=? WHERE id=?", (count, file_id))


def get_files(page=1, per_page=100, search='', only_untranslated=False, only_translatable=True, file_kind=None, only_completed=False, only_reviewed=False, only_archived=False, include_archived=False):
    offset = (page - 1) * per_page
    conditions = []
    params = []

    if only_archived:
        conditions.append("archived=1")
    elif not include_archived:
        conditions.append("archived=0")
    if only_translatable:
        conditions.append("is_translatable=1")
    if file_kind:
        if isinstance(file_kind, (list, tuple, set)):
            placeholders = ','.join('?' for _ in file_kind)
            conditions.append(f"file_kind IN ({placeholders})")
            params.extend(file_kind)
        else:
            conditions.append("file_kind=?")
            params.append(file_kind)
    if search:
        conditions.append("(filename LIKE ? OR name_field LIKE ?)")
        params.extend([f'%{search}%', f'%{search}%'])
    if only_untranslated:
        conditions.append("translated_count < (string_count - (SELECT COUNT(*) FROM strings WHERE file_id=files.id AND is_empty=1))")
    if only_completed:
        conditions.append(
            "string_count > 0 AND translated_count >= "
            "(string_count - (SELECT COUNT(*) FROM strings WHERE file_id=files.id AND is_empty=1))"
        )
    if only_reviewed:
        conditions.append("reviewed=1")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM files {where}", params).fetchone()[0]
        rows = conn.execute(
            f"""SELECT files.*,
                       (SELECT COUNT(*) FROM strings WHERE file_id=files.id AND is_empty=1) AS empty_count
                FROM files {where} ORDER BY filename LIMIT ? OFFSET ?""",
            params + [per_page, offset]
        ).fetchall()
    return [dict(r) for r in rows], total


def get_file_strings(file_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM strings WHERE file_id=? ORDER BY string_index",
            (file_id,)
        ).fetchall()
    return [dict(r) for r in rows]


def search_strings(query, page=1, per_page=50, only_translatable=True, file_kind=None):
    offset = (page - 1) * per_page
    conditions = ["(s.original LIKE ? OR s.translated LIKE ?)"]
    params = [f'%{query}%', f'%{query}%']
    if only_translatable:
        conditions.append("f.is_translatable=1")
    if file_kind:
        conditions.append(f"f.file_kind IN ({','.join('?' for _ in file_kind)})")
        params.extend(file_kind)
    where = "WHERE " + " AND ".join(conditions)

    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id {where}",
            params
        ).fetchone()[0]
        rows = conn.execute(
            f"""SELECT s.file_id, s.string_index, s.original, s.translated,
                       f.filename, f.name_field, f.file_kind
                FROM strings s JOIN files f ON s.file_id=f.id
                {where}
                ORDER BY f.filename, s.string_index
                LIMIT ? OFFSET ?""",
            params + [per_page, offset]
        ).fetchall()
    return [dict(r) for r in rows], total


def update_translation(file_id, string_index, translated, propagate=True):
    """Save one translation. By default the same text is applied to every
    other string sharing the identical original — the corpus repeats itself
    about 2.5x, so propagating is what makes ~175k strings tractable."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT original FROM strings WHERE file_id=? AND string_index=?",
            (file_id, string_index)
        ).fetchone()
        conn.execute("""
            UPDATE strings SET translated=?, updated_at=datetime('now'), origin='human'
            WHERE file_id=? AND string_index=?
        """, (translated, file_id, string_index))
        _update_translated_count(conn, file_id)
        conn.execute("UPDATE files SET reviewed=0 WHERE id=?", (file_id,))

        if propagate and row and row['original']:
            propagated = _propagate(conn, row['original'], translated, origin='human',
                                    kinds=_kinds_of_file(conn, file_id))
            return propagated
    return 0


def update_duration_override(file_id, string_index, duration_ms):
    """Save a manual caption-duration override (ms), or clear it (None) to
    fall back to the studio default. Not propagated by identical original
    text like translations are — the same line can appear in different
    cutscenes with different pacing, so one scene's timing fix would be
    wrong applied blindly to another."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE strings SET duration_ms_override=? WHERE file_id=? AND string_index=?",
            (duration_ms, file_id, string_index),
        )


_COMPLETE_SQL = (
    "string_count > 0 AND translated_count >= "
    "(string_count - (SELECT COUNT(*) FROM strings WHERE file_id=files.id AND is_empty=1))"
)


def set_reviewed(file_id, reviewed):
    """Mark a file reviewed/unreviewed. Review is a manual human sign-off,
    not gated on 100% translation — some fields (item codes, placeholders,
    etc.) are legitimately left untranslated, and inject_tr2 already falls
    back to the original text per-string for anything left blank."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE files SET reviewed=? WHERE id=?",
            (1 if reviewed else 0, file_id)
        )
        return cur.rowcount > 0


def review_all_completed(kinds=None):
    """Mark every 100%-translated, not-yet-reviewed file as reviewed.
    Returns how many files were approved. A convenience shortcut, not a
    requirement — files below 100% still need a manual review via
    set_reviewed()."""
    sc, sp = _kind_clause(kinds)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE files SET reviewed=1 WHERE reviewed=0 AND {_COMPLETE_SQL}{sc}", sp
        )
        return cur.rowcount


def is_file_reviewed(file_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM files WHERE id=? AND reviewed=1",
            (file_id,)
        ).fetchone()
    return row is not None


def _propagate(conn, original, translated, origin='human', overwrite=False, kinds=None):
    """Fill in every other occurrence of `original`. Without `overwrite` an
    existing translation is left alone, so a bulk machine pass can never
    clobber text a human already fixed. With `kinds`, only files of those
    file_kinds are touched (see SOURCES)."""
    guard = "" if overwrite else " AND (translated IS NULL OR translated='')"
    scope, scope_params = _kind_clause(kinds)
    file_scope = f" AND file_id IN (SELECT id FROM files WHERE 1=1{scope})" if kinds else ""
    cur = conn.execute(f"""
        UPDATE strings SET translated=?, origin=?
        WHERE original=? AND original!=''{guard}{file_scope}
    """, (translated, origin, original, *scope_params))
    affected = cur.rowcount
    if affected:
        for r in conn.execute(
            f"SELECT DISTINCT file_id FROM strings WHERE original=? AND original!=''{file_scope}",
            (original, *scope_params)
        ).fetchall():
            _update_translated_count(conn, r['file_id'])
            conn.execute("UPDATE files SET reviewed=0 WHERE id=?", (r['file_id'],))
    return affected


def propagate_translation(original, translated, origin='human', overwrite=False, kinds=None):
    with get_conn() as conn:
        return _propagate(conn, original, translated, origin=origin, overwrite=overwrite, kinds=kinds)


def get_untranslated_originals(limit=None, min_len=1, file_id=None):
    """Distinct originals still lacking a translation, longest first so a
    capped machine-translation run spends its budget on real prose rather
    than on one-word labels.

    With `file_id`, only that file's strings are considered — translating one
    open file at a time keeps each run small enough to review before spending
    more of the monthly quota. Occurrence counts span that file's source group
    (or the whole corpus without `file_id`), matching how far a translation
    propagates.
    """
    kinds = None
    if file_id:
        with get_conn() as conn:
            kinds = _kinds_of_file(conn, file_id)
    scope, scope_params = _kind_clause(kinds, 'f2.file_kind')
    sql = f"""
        SELECT s.original,
               (SELECT COUNT(*) FROM strings s2 JOIN files f2 ON f2.id = s2.file_id
                WHERE s2.original = s.original{scope}) AS occurrences,
               LENGTH(s.original) AS len
        FROM strings s JOIN files f ON f.id = s.file_id
        WHERE f.is_translatable=1 AND s.is_empty=0
          AND s.original != '' AND LENGTH(s.original) >= ?
          AND (s.translated IS NULL OR s.translated = '')
    """
    params = scope_params + [min_len]
    if file_id:
        sql += " AND s.file_id = ?"
        params.append(file_id)
    sql += " GROUP BY s.original ORDER BY len DESC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def record_mt_usage(chars, strings=1):
    """Add to this month's machine-translation tally.

    DeepL's own /usage endpoint is the authority, but it only answers when the
    network does and it resets on their billing cycle. Keeping a local monthly
    tally means the UI can always show how much of the free allowance this
    project has spent, and it survives losing the key or going offline.
    """
    month = _current_month()
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mt_usage (
                month   TEXT PRIMARY KEY,
                chars   INTEGER NOT NULL DEFAULT 0,
                strings INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            INSERT INTO mt_usage (month, chars, strings) VALUES (?, ?, ?)
            ON CONFLICT(month) DO UPDATE SET
                chars = chars + excluded.chars,
                strings = strings + excluded.strings
        """, (month, chars, strings))


def get_mt_usage(month=None):
    month = month or _current_month()
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mt_usage (
                month   TEXT PRIMARY KEY,
                chars   INTEGER NOT NULL DEFAULT 0,
                strings INTEGER NOT NULL DEFAULT 0
            )
        """)
        row = conn.execute("SELECT chars, strings FROM mt_usage WHERE month=?", (month,)).fetchone()
        history = [dict(r) for r in conn.execute(
            "SELECT month, chars, strings FROM mt_usage ORDER BY month DESC LIMIT 6").fetchall()]
    return {
        'month': month,
        'chars': row['chars'] if row else 0,
        'strings': row['strings'] if row else 0,
        'history': history,
    }


def _current_month():
    from datetime import datetime
    return datetime.now().strftime('%Y-%m')


def apply_translations_bulk(pairs, origin='mt', overwrite=False, kinds=None):
    """Apply many (original, translated) pairs in one transaction."""
    applied = 0
    with get_conn() as conn:
        for original, translated in pairs:
            if translated:
                applied += _propagate(conn, original, translated, origin=origin,
                                      overwrite=overwrite, kinds=kinds)
    return applied


def get_stats(kinds=None):
    """Header counters, optionally restricted to one source group. Always
    includes `sources`: per-group file counts for the tab badges."""
    sc, sp = _kind_clause(kinds, 'f.file_kind')
    with get_conn() as conn:
        total_files = conn.execute(f"SELECT COUNT(*) FROM files f WHERE f.is_translatable=1 AND f.archived=0{sc}", sp).fetchone()[0]
        total_strings = conn.execute(
            f"SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id WHERE f.is_translatable=1 AND f.archived=0 AND s.is_empty=0{sc}", sp
        ).fetchone()[0]
        translated_strings = conn.execute(
            f"SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id WHERE f.is_translatable=1 AND f.archived=0 AND s.is_empty=0 AND s.translated!=''{sc}", sp
        ).fetchone()[0]
        completed_files = conn.execute(
            f"""SELECT COUNT(*) FROM files f WHERE f.is_translatable=1 AND f.archived=0
               AND f.translated_count >= (f.string_count - (
                   SELECT COUNT(*) FROM strings WHERE file_id=f.id AND is_empty=1
               ))
               AND f.string_count > 0{sc}""", sp
        ).fetchone()[0]
        reviewed_files = conn.execute(
            f"SELECT COUNT(*) FROM files f WHERE f.is_translatable=1 AND f.archived=0 AND f.reviewed=1{sc}", sp
        ).fetchone()[0]
        archived_files = conn.execute(
            f"SELECT COUNT(*) FROM files f WHERE f.is_translatable=1 AND f.archived=1{sc}", sp
        ).fetchone()[0]
        by_kind = {}
        for kind, archived, n in conn.execute(
            "SELECT file_kind, archived, COUNT(*) FROM files WHERE is_translatable=1 GROUP BY 1, 2"
        ).fetchall():
            by_kind.setdefault(kind, [0, 0])[1 if archived else 0] = n
    sources = {key: [sum(by_kind.get(k, [0, 0])[i] for k in ks) for i in (0, 1)]
               for key, ks in SOURCES.items()}
    sources['all'] = [sum(v[i] for v in by_kind.values()) for i in (0, 1)]
    return {
        'sources': sources,  # {key: [visible, archived]}
        'total_files': total_files,
        'completed_files': completed_files,
        'reviewed_files': reviewed_files,
        'total_strings': total_strings,
        'translated_strings': translated_strings,
        'archived_files': archived_files,
    }


def get_file_by_id(file_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    return dict(row) if row else None


def delete_file(file_id):
    """Remove a file and its strings (cascade) from the database."""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM files WHERE id=?", (file_id,))
    return cur.rowcount > 0


def delete_all_files(kinds=None):
    """Remove every file (of `kinds`, if given) and its strings (cascade)."""
    sc, sp = _kind_clause(kinds)
    with get_conn() as conn:
        cur = conn.execute(f"DELETE FROM files WHERE 1=1{sc}", sp)
    return cur.rowcount


def set_archived(file_id, archived):
    """Archive/unarchive one file. Archiving only hides it from the default
    list and from get_stats() — strings and translations are untouched, and
    unarchiving brings it back exactly as it was."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE files SET archived=? WHERE id=?",
            (1 if archived else 0, file_id)
        )
    return cur.rowcount > 0


def archive_all(kinds=None):
    """Archive every currently-visible (non-archived) file. Returns how many
    were archived."""
    sc, sp = _kind_clause(kinds)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE files SET archived=1 WHERE archived=0{sc}", sp)
    return cur.rowcount


def unarchive_all(kinds=None):
    """Bring every archived file back into view. Returns how many were
    restored."""
    sc, sp = _kind_clause(kinds)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE files SET archived=0 WHERE archived=1{sc}", sp)
    return cur.rowcount
