import os
import sqlite3
import json
import uuid
from contextlib import contextmanager
from typing import Dict, List, Optional


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(CURRENT_DIR, "..", "app_data.db")


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE,
                password_hash TEXT,
                display_name TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        user_cols = cur.execute("PRAGMA table_info(users)").fetchall()
        user_col_names = {c["name"] for c in user_cols}
        if "email" not in user_col_names:
            cur.execute("ALTER TABLE users ADD COLUMN email TEXT")
        if "password_hash" not in user_col_names:
            cur.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "display_name" not in user_col_names:
            cur.execute("ALTER TABLE users ADD COLUMN display_name TEXT DEFAULT ''")
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email
            ON users(email) WHERE email IS NOT NULL
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT 'New chat',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id),
                FOREIGN KEY(document_id) REFERENCES documents(id)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sources TEXT DEFAULT '[]',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(chat_id) REFERENCES chats(id)
            )
            """
        )
        # Backward-compatible migration for existing DB files.
        cols = cur.execute("PRAGMA table_info(messages)").fetchall()
        col_names = {c["name"] for c in cols}
        if "sources" not in col_names:
            cur.execute("ALTER TABLE messages ADD COLUMN sources TEXT DEFAULT '[]'")
        chat_cols = cur.execute("PRAGMA table_info(chats)").fetchall()
        chat_col_names = {c["name"] for c in chat_cols}
        if "title" not in chat_col_names:
            cur.execute("ALTER TABLE chats ADD COLUMN title TEXT NOT NULL DEFAULT 'New chat'")
        doc_cols = cur.execute("PRAGMA table_info(documents)").fetchall()
        doc_col_names = {c["name"] for c in doc_cols}
        if "status" not in doc_col_names:
            cur.execute(
                "ALTER TABLE documents ADD COLUMN status TEXT NOT NULL DEFAULT 'ready'"
            )
        if "error_message" not in doc_col_names:
            cur.execute("ALTER TABLE documents ADD COLUMN error_message TEXT")
        if "status_message" not in doc_col_names:
            cur.execute("ALTER TABLE documents ADD COLUMN status_message TEXT")


def ensure_user(user_id: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (id) VALUES (?)",
            (user_id,),
        )


def create_account(email: str, password_hash: str, display_name: str = "") -> Dict:
    user_id = uuid.uuid4().hex
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (id, email, password_hash, display_name)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, email.lower().strip(), password_hash, display_name.strip()),
        )
    return get_user_by_id(user_id)


def get_user_by_email(email: str) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, email, password_hash, display_name, created_at
            FROM users
            WHERE email = ?
            """,
            (email.lower().strip(),),
        ).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: str) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, email, password_hash, display_name, created_at
            FROM users
            WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        return dict(row) if row else None


def create_document(
    document_id: str,
    user_id: str,
    filename: str,
    storage_path: str,
    status: str = "pending",
):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO documents (id, user_id, filename, storage_path, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (document_id, user_id, filename, storage_path, status),
        )


def update_document_status(
    document_id: str,
    user_id: str,
    status: str,
    error_message: Optional[str] = None,
    status_message: Optional[str] = None,
):
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE documents
            SET status = ?,
                error_message = ?,
                status_message = ?
            WHERE id = ? AND user_id = ?
            """,
            (status, error_message, status_message, document_id, user_id),
        )


def get_document_for_user(document_id: str, user_id: str) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, filename, storage_path, status,
                   error_message, status_message, created_at
            FROM documents
            WHERE id = ? AND user_id = ?
            """,
            (document_id, user_id),
        ).fetchone()
        return dict(row) if row else None


def list_documents_for_user(user_id: str) -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, filename, status, error_message, created_at
            FROM documents
            WHERE user_id = ?
            ORDER BY created_at DESC
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def delete_document_for_user(document_id: str, user_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id FROM documents
            WHERE id = ? AND user_id = ?
            """,
            (document_id, user_id),
        ).fetchone()
        if not row:
            return False

        conn.execute(
            """
            DELETE FROM messages
            WHERE chat_id IN (
                SELECT id FROM chats WHERE document_id = ? AND user_id = ?
            )
            """,
            (document_id, user_id),
        )
        conn.execute(
            """
            DELETE FROM chats
            WHERE document_id = ? AND user_id = ?
            """,
            (document_id, user_id),
        )
        conn.execute(
            """
            DELETE FROM documents
            WHERE id = ? AND user_id = ?
            """,
            (document_id, user_id),
        )
        return True


def ensure_chat(chat_id: str, user_id: str, document_id: str):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO chats (id, user_id, document_id)
            VALUES (?, ?, ?)
            """,
            (chat_id, user_id, document_id),
        )


def create_chat(chat_id: str, user_id: str, document_id: str, title: str = "New chat"):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO chats (id, user_id, document_id, title)
            VALUES (?, ?, ?, ?)
            """,
            (chat_id, user_id, document_id, title),
        )


def get_chat_for_user(chat_id: str, user_id: str) -> Optional[Dict]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, document_id, title, created_at
            FROM chats
            WHERE id = ? AND user_id = ?
            """,
            (chat_id, user_id),
        ).fetchone()
        return dict(row) if row else None


def rename_chat(chat_id: str, user_id: str, title: str):
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE chats
            SET title = ?
            WHERE id = ? AND user_id = ?
            """,
            (title, chat_id, user_id),
        )


def delete_chat(chat_id: str, user_id: str):
    with get_conn() as conn:
        conn.execute(
            """
            DELETE FROM messages
            WHERE chat_id = ? AND chat_id IN (
                SELECT id FROM chats WHERE id = ? AND user_id = ?
            )
            """,
            (chat_id, chat_id, user_id),
        )
        conn.execute(
            """
            DELETE FROM chats
            WHERE id = ? AND user_id = ?
            """,
            (chat_id, user_id),
        )


def add_message(chat_id: str, role: str, content: str, sources: Optional[List[str]] = None):
    serialized_sources = json.dumps(sources or [])
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO messages (chat_id, role, content, sources)
            VALUES (?, ?, ?, ?)
            """,
            (chat_id, role, content, serialized_sources),
        )


def list_chats_for_user(user_id: str, document_id: Optional[str] = None) -> List[Dict]:
    with get_conn() as conn:
        if document_id:
            rows = conn.execute(
                """
                SELECT id, user_id, document_id, title, created_at
                FROM chats
                WHERE user_id = ? AND document_id = ?
                ORDER BY created_at DESC
                """,
                (user_id, document_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, user_id, document_id, title, created_at
                FROM chats
                WHERE user_id = ?
                ORDER BY created_at DESC
                """,
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def list_messages_for_chat(chat_id: str, user_id: str) -> List[Dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT m.id, m.role, m.content, m.sources, m.created_at
            FROM messages m
            JOIN chats c ON c.id = m.chat_id
            WHERE m.chat_id = ? AND c.user_id = ?
            ORDER BY m.id ASC
            """,
            (chat_id, user_id),
        ).fetchall()
        output = []
        for row in rows:
            item = dict(row)
            try:
                item["sources"] = json.loads(item.get("sources") or "[]")
            except Exception:
                item["sources"] = []
            output.append(item)
        return output
