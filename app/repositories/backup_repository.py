"""Local settings and history. A workstation can log failures even when PostgreSQL is down."""
from contextlib import contextmanager, closing
import sqlite3


class BackupRepository:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("""CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK(id=1), backup_dir TEXT,
                backup_on_startup INTEGER, backup_on_shutdown INTEGER, max_backups INTEGER)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, backup_type TEXT, file_name TEXT, file_path TEXT,
                status TEXT, error_message TEXT, created_by_name TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime')))""")
            yield conn

    def settings(self):
        with self.connect() as conn:
            return dict(conn.execute("SELECT * FROM settings WHERE id=1").fetchone() or {})

    def decline(self, keep):
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO settings VALUES (1, NULL, 0, 0, ?)", (keep,))

    def set_folder(self, folder, keep):
        with self.connect() as conn:
            conn.execute("""INSERT INTO settings VALUES (1, ?, 1, 1, ?)
                            ON CONFLICT(id) DO UPDATE SET backup_dir=excluded.backup_dir,
                            backup_on_startup=CASE WHEN backup_dir IS NULL THEN 1 ELSE backup_on_startup END,
                            backup_on_shutdown=CASE WHEN backup_dir IS NULL THEN 1 ELSE backup_on_shutdown END""", (folder, keep))

    def configure(self, start, stop, keep):
        with self.connect() as conn:
            if not conn.execute("""UPDATE settings SET backup_on_startup=?, backup_on_shutdown=?,
                                   max_backups=? WHERE id=1 AND backup_dir IS NOT NULL""", (start, stop, keep)).rowcount:
                raise ValueError("اختار مجلد النسخ الأول.")

    def record(self, kind, path, error, user):
        with self.connect() as conn:
            conn.execute("""INSERT INTO history(backup_type,file_name,file_path,status,error_message,created_by_name)
                            VALUES(?,?,?,?,?,?)""", (kind, path.name, str(path), "failed" if error else "success",
                                                     error, user))

    def recent(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT 500")]

    def automatic(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("""SELECT * FROM history WHERE status='success'
                    AND backup_type IN ('startup','shutdown') ORDER BY id DESC""")]

    def get(self, key):
        with self.connect() as conn:
            return dict(conn.execute("SELECT * FROM history WHERE id=?", (key,)).fetchone() or {})

    def remove(self, key):
        with self.connect() as conn:
            conn.execute("DELETE FROM history WHERE id=?", (key,))
