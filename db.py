# db.py
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional

from config import DEFAULT_RULES
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "bloggers.db"


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        cur = conn.cursor()
        # заявки
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_user_id INTEGER,
                tg_username TEXT,
                link TEXT,
                topic TEXT,
                followers INTEGER,
                avg_reach INTEGER,
                er REAL,
                city TEXT,
                country TEXT,
                audience_country TEXT,
                age_main TEXT,
                gender TEXT,
                stats_image_path TEXT,
                decision TEXT,           -- approved / rejected / maybe / pending
                score REAL,
                reason TEXT,
                raw_ai_json TEXT,
                tariff TEXT,
                created_at TEXT,
                updated_at TEXT
            )
            """
        )

        # на случай старой схемы без столбца tariff
        try:
            cur.execute("ALTER TABLE applications ADD COLUMN tariff TEXT")
        except sqlite3.OperationalError:
            # столбец уже есть — игнорируем
            pass

        # таблица с правилами (одна строка)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS rules (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                text TEXT
            )
            """
        )
        cur.execute("SELECT COUNT(*) AS c FROM rules")
        if cur.fetchone()["c"] == 0:
            cur.execute("INSERT INTO rules (id, text) VALUES (1, ?)", (DEFAULT_RULES,))
        conn.commit()


def create_application(
    tg_user_id: int,
    tg_username: Optional[str],
    link: str,
    stats_image_path: Optional[str] = None,
    tariff: Optional[str] = None,
) -> int:
    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO applications (
                tg_user_id, tg_username, link, stats_image_path,
                decision, tariff, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (tg_user_id, tg_username, link, stats_image_path, tariff, now, now),
        )
        conn.commit()
        return cur.lastrowid


def update_application_fields(app_id: int, data: Dict[str, Any]):
    if not data:
        return
    data["updated_at"] = datetime.utcnow().isoformat()
    cols = ", ".join(f"{k} = ?" for k in data.keys())
    values = list(data.values()) + [app_id]
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE applications SET {cols} WHERE id = ?", values)
        conn.commit()


def list_applications(
    decision: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> List[sqlite3.Row]:
    with get_conn() as conn:
        cur = conn.cursor()
        if decision and decision != "all":
            cur.execute(
                """
                SELECT * FROM applications
                WHERE decision = ?
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (decision, limit, offset),
            )
        else:
            cur.execute(
                """
                SELECT * FROM applications
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            )
        return cur.fetchall()


def get_application(app_id: int) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM applications WHERE id = ?", (app_id,))
        row = cur.fetchone()
        return row


def set_decision(app_id: int, decision: str, reason: str = "", score: float = 0.0):
    update_application_fields(
        app_id,
        {
            "decision": decision,
            "reason": reason,
            "score": score,
        },
    )


def export_all() -> List[sqlite3.Row]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM applications ORDER BY created_at DESC")
        return cur.fetchall()


def load_rules() -> str:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT text FROM rules WHERE id = 1")
        row = cur.fetchone()
        return row["text"] if row else ""


def save_rules(text: str):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rules (id, text) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET text = excluded.text
            """,
            (text,),
        )
        conn.commit()
