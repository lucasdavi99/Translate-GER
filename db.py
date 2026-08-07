import sqlite3
import os
from contextlib import contextmanager

DB_PATH = os.path.join(os.path.dirname(__file__), 'translations.db')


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


def upsert_file(filename, filepath, name_field, encoding, string_count, strings_data, is_translatable=True, conn=None):
    """Insert or replace a file and all its strings.

    If `conn` is given, reuses that open connection/transaction (caller commits) —
    lets batch imports avoid opening a new SQLite connection per file.
    """
    if conn is not None:
        return _upsert_file(conn, filename, filepath, name_field, encoding, string_count, strings_data, is_translatable)
    with get_conn() as conn:
        return _upsert_file(conn, filename, filepath, name_field, encoding, string_count, strings_data, is_translatable)


def _upsert_file(conn, filename, filepath, name_field, encoding, string_count, strings_data, is_translatable):
    conn.execute("""
        INSERT INTO files (filename, filepath, name_field, encoding, string_count, is_translatable)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(filename) DO UPDATE SET
            filepath=excluded.filepath,
            name_field=excluded.name_field,
            encoding=excluded.encoding,
            string_count=excluded.string_count,
            is_translatable=excluded.is_translatable
    """, (filename, filepath, name_field, encoding, string_count, 1 if is_translatable else 0))

    file_id = conn.execute("SELECT id FROM files WHERE filename=?", (filename,)).fetchone()['id']

    # Upsert strings (preserve existing translations)
    conn.executemany("""
        INSERT INTO strings (file_id, string_index, original, is_empty)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(file_id, string_index) DO UPDATE SET
            original=excluded.original,
            is_empty=excluded.is_empty
    """, [(file_id, s['id'], s['original'], 1 if s['original'] == '' else 0) for s in strings_data])

    _update_translated_count(conn, file_id)
    return file_id


def _update_translated_count(conn, file_id):
    count = conn.execute("""
        SELECT COUNT(*) FROM strings
        WHERE file_id=? AND translated != '' AND is_empty=0
    """, (file_id,)).fetchone()[0]
    conn.execute("UPDATE files SET translated_count=? WHERE id=?", (count, file_id))


def get_files(page=1, per_page=100, search='', only_untranslated=False, only_translatable=True):
    offset = (page - 1) * per_page
    conditions = []
    params = []

    if only_translatable:
        conditions.append("is_translatable=1")
    if search:
        conditions.append("(filename LIKE ? OR name_field LIKE ?)")
        params.extend([f'%{search}%', f'%{search}%'])
    if only_untranslated:
        conditions.append("translated_count < (string_count - (SELECT COUNT(*) FROM strings WHERE file_id=files.id AND is_empty=1))")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    with get_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM files {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM files {where} ORDER BY filename LIMIT ? OFFSET ?",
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


def search_strings(query, page=1, per_page=50, only_translatable=True):
    offset = (page - 1) * per_page
    conditions = ["(s.original LIKE ? OR s.translated LIKE ?)"]
    params = [f'%{query}%', f'%{query}%']
    if only_translatable:
        conditions.append("f.is_translatable=1")
    where = "WHERE " + " AND ".join(conditions)

    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id {where}",
            params
        ).fetchone()[0]
        rows = conn.execute(
            f"""SELECT s.file_id, s.string_index, s.original, s.translated,
                       f.filename, f.name_field
                FROM strings s JOIN files f ON s.file_id=f.id
                {where}
                ORDER BY f.filename, s.string_index
                LIMIT ? OFFSET ?""",
            params + [per_page, offset]
        ).fetchall()
    return [dict(r) for r in rows], total


def update_translation(file_id, string_index, translated):
    with get_conn() as conn:
        conn.execute("""
            UPDATE strings SET translated=?, updated_at=datetime('now')
            WHERE file_id=? AND string_index=?
        """, (translated, file_id, string_index))
        _update_translated_count(conn, file_id)


def get_stats():
    with get_conn() as conn:
        total_files = conn.execute("SELECT COUNT(*) FROM files WHERE is_translatable=1").fetchone()[0]
        total_strings = conn.execute(
            "SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id WHERE f.is_translatable=1 AND s.is_empty=0"
        ).fetchone()[0]
        translated_strings = conn.execute(
            "SELECT COUNT(*) FROM strings s JOIN files f ON s.file_id=f.id WHERE f.is_translatable=1 AND s.is_empty=0 AND s.translated!=''"
        ).fetchone()[0]
        completed_files = conn.execute(
            """SELECT COUNT(*) FROM files f WHERE f.is_translatable=1
               AND f.translated_count >= (f.string_count - (
                   SELECT COUNT(*) FROM strings WHERE file_id=f.id AND is_empty=1
               ))
               AND f.string_count > 0"""
        ).fetchone()[0]
    return {
        'total_files': total_files,
        'completed_files': completed_files,
        'total_strings': total_strings,
        'translated_strings': translated_strings,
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


def delete_all_files():
    """Remove every file and its strings (cascade) from the database."""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM files")
    return cur.rowcount
