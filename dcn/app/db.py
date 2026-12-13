import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.processing.deduplication import generate_packet_hash, haversine_meters

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "dcn.db"
DISTANCE_THRESHOLD_METERS = 20.0
SPATIAL_TTL_SECONDS = 300


def get_db_path() -> Path:
    env_path = os.environ.get("DCN_DATABASE_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                packet_id TEXT NOT NULL UNIQUE,
                sender_id TEXT NOT NULL,
                timestamp REAL NOT NULL,
                message TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                is_sos_button INTEGER NOT NULL DEFAULT 0,
                priority_label TEXT,
                processing_status TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE,
                created_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_created_at ON messages(created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_content_hash ON messages(content_hash)"
        )


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "packet_id": row["packet_id"],
        "sender_id": row["sender_id"],
        "timestamp": row["timestamp"],
        "message": row["message"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "is_sos_button": bool(row["is_sos_button"]),
        "priority_label": row["priority_label"],
        "processing_status": row["processing_status"],
    }


def find_stored_duplicate(
    sender_id: str,
    timestamp: float,
    content: str,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> Tuple[bool, str]:
    content_hash = generate_packet_hash(sender_id, timestamp, content)
    with db_session() as conn:
        exact = conn.execute(
            "SELECT id FROM messages WHERE content_hash = ?",
            (content_hash,),
        ).fetchone()
        if exact:
            return True, "EXACT_HASH_MATCH"

        if lat is not None and lon is not None:
            cutoff = time.time() - SPATIAL_TTL_SECONDS
            rows = conn.execute(
                """
                SELECT latitude, longitude
                FROM messages
                WHERE message = ?
                  AND latitude IS NOT NULL
                  AND longitude IS NOT NULL
                  AND created_at >= ?
                """,
                (content, cutoff),
            ).fetchall()
            for row in rows:
                dist = haversine_meters(lat, lon, row["latitude"], row["longitude"])
                if dist <= DISTANCE_THRESHOLD_METERS:
                    return True, f"SPATIAL_CLUSTER_MATCH_{int(dist)}M"

    return False, "UNIQUE_PACKET"


def insert_message(
    packet_id: str,
    sender_id: str,
    timestamp: float,
    message: str,
    latitude: Optional[float],
    longitude: Optional[float],
    is_sos_button: bool,
    priority_label: Optional[str],
    processing_status: str,
) -> int:
    content_hash = generate_packet_hash(sender_id, timestamp, message)
    with db_session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO messages (
                packet_id, sender_id, timestamp, message, latitude, longitude,
                is_sos_button, priority_label, processing_status, content_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                packet_id,
                sender_id,
                timestamp,
                message,
                latitude,
                longitude,
                1 if is_sos_button else 0,
                priority_label,
                processing_status,
                content_hash,
                time.time(),
            ),
        )
        return int(cursor.lastrowid)


def list_messages(limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, packet_id, sender_id, timestamp, message, latitude, longitude,
                   is_sos_button, priority_label, processing_status
            FROM messages
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        return [_row_to_dict(row) for row in rows]


def get_message_by_id(message_id: int) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT id, packet_id, sender_id, timestamp, message, latitude, longitude,
                   is_sos_button, priority_label, processing_status
            FROM messages
            WHERE id = ?
            """,
            (message_id,),
        ).fetchone()
        return _row_to_dict(row) if row else None


def count_messages() -> int:
    with db_session() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()
        return int(row["n"]) if row else 0


def clear_messages() -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM messages")
