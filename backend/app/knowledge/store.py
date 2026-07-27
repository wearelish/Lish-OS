"""MemoryStore — SQLite-backed persistent memory store.

Uses only Python stdlib (sqlite3) — no extra dependencies.

Schema
------
memories        — main records table
memories_fts    — FTS5 virtual table for full-text search
memory_tags     — normalised tag storage

Memory types
------------
conversation  — user ↔ assistant message exchanges
repository    — project/repo analysis summaries
knowledge     — synthesised facts and learnings
decision      — important choices and their rationale
task          — completed workflow / execution plan records
tool_usage    — tool invocation outcomes
error         — failures and how they were resolved

Design
------
- All I/O is synchronous (run inside asyncio.to_thread by the engine).
- WAL journal mode for safe concurrent readers.
- FTS5 full-text search on title + summary + content.
- importance_score float 0.0–1.0; 1.0 = critical / never delete.
- Tags stored as JSON array string in the main table, also in memory_tags
  for fast tag-based queries.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

# ── Memory types ──────────────────────────────────────────────────────────────

class MemoryType(str, Enum):
    CONVERSATION = "conversation"
    REPOSITORY   = "repository"
    KNOWLEDGE    = "knowledge"
    DECISION     = "decision"
    TASK         = "task"
    TOOL_USAGE   = "tool_usage"
    ERROR        = "error"


# ── Record dataclass ──────────────────────────────────────────────────────────

@dataclass
class MemoryRecord:
    """A single persistent memory record.

    Attributes:
        memory_id:       UUID primary key.
        type:            Memory category (MemoryType enum value).
        title:           Short human-readable title.
        summary:         One-paragraph summary (indexed for search).
        content:         Full content / raw data.
        importance_score: 0.0 (ephemeral) – 1.0 (critical, never delete).
        tags:            List of keyword tags.
        source:          Origin of this memory (e.g. "task_api", "planner").
        repository_id:   Optional: links this memory to a specific repository.
        created_at:      UTC ISO-8601 timestamp.
        updated_at:      UTC ISO-8601 timestamp.
        metadata:        Arbitrary JSON-serialisable extra data.
    """
    title:            str
    summary:          str
    content:          str
    type:             MemoryType          = MemoryType.KNOWLEDGE
    importance_score: float               = 0.5
    tags:             list[str]           = field(default_factory=list)
    source:           str                 = ""
    repository_id:    str                 = ""
    memory_id:        str                 = field(default_factory=lambda: str(uuid.uuid4()))
    created_at:       str                 = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at:       str                 = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    metadata:         dict[str, Any]      = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id":        self.memory_id,
            "type":             self.type.value if isinstance(self.type, MemoryType) else self.type,
            "title":            self.title,
            "summary":          self.summary,
            "content":          self.content,
            "importance_score": self.importance_score,
            "tags":             self.tags,
            "source":           self.source,
            "repository_id":    self.repository_id,
            "created_at":       self.created_at,
            "updated_at":       self.updated_at,
            "metadata":         self.metadata,
        }


# ── DDL ───────────────────────────────────────────────────────────────────────

_DDL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS memories (
    memory_id        TEXT PRIMARY KEY,
    type             TEXT NOT NULL DEFAULT 'knowledge',
    repository_id    TEXT NOT NULL DEFAULT '',
    title            TEXT NOT NULL DEFAULT '',
    summary          TEXT NOT NULL DEFAULT '',
    content          TEXT NOT NULL DEFAULT '',
    importance_score REAL NOT NULL DEFAULT 0.5,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    tags             TEXT NOT NULL DEFAULT '[]',
    source           TEXT NOT NULL DEFAULT '',
    metadata         TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_memories_type         ON memories(type);
CREATE INDEX IF NOT EXISTS idx_memories_repository   ON memories(repository_id);
CREATE INDEX IF NOT EXISTS idx_memories_importance   ON memories(importance_score DESC);
CREATE INDEX IF NOT EXISTS idx_memories_created      ON memories(created_at DESC);

CREATE TABLE IF NOT EXISTS memory_tags (
    memory_id TEXT NOT NULL REFERENCES memories(memory_id) ON DELETE CASCADE,
    tag       TEXT NOT NULL,
    PRIMARY KEY (memory_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_tags_tag ON memory_tags(tag);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
    USING fts5(
        memory_id UNINDEXED,
        title,
        summary,
        content,
        content='memories',
        content_rowid='rowid'
    );

CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, memory_id, title, summary, content)
    VALUES (new.rowid, new.memory_id, new.title, new.summary, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, memory_id, title, summary, content)
    VALUES ('delete', old.rowid, old.memory_id, old.title, old.summary, old.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, memory_id, title, summary, content)
    VALUES ('delete', old.rowid, old.memory_id, old.title, old.summary, old.content);
    INSERT INTO memories_fts(rowid, memory_id, title, summary, content)
    VALUES (new.rowid, new.memory_id, new.title, new.summary, new.content);
END;
"""


# ── MemoryStore ───────────────────────────────────────────────────────────────

class MemoryStore:
    """Thread-safe SQLite-backed persistent memory store.

    Args:
        db_path: Path to the SQLite database file.
                 Use ``:memory:`` for an in-memory database (tests only).
    """

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock    = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._init_db()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def _init_db(self) -> None:
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            self._db_path,
            check_same_thread=False,
            isolation_level=None,   # autocommit; we manage transactions manually
        )
        self._conn.row_factory = sqlite3.Row
        self._execute_script(_DDL)
        logger.info("memory store initialised", db_path=self._db_path)

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def save(self, record: MemoryRecord) -> MemoryRecord:
        """Insert or replace a memory record. Returns the saved record."""
        now = datetime.now(timezone.utc).isoformat()
        record.updated_at = now
        tags_json = json.dumps(record.tags)
        meta_json = json.dumps(record.metadata)
        type_val  = record.type.value if isinstance(record.type, MemoryType) else record.type

        with self._lock:
            assert self._conn
            cur = self._conn.execute(
                """INSERT INTO memories
                   (memory_id, type, repository_id, title, summary, content,
                    importance_score, created_at, updated_at, tags, source, metadata)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(memory_id) DO UPDATE SET
                     type=excluded.type, repository_id=excluded.repository_id,
                     title=excluded.title, summary=excluded.summary,
                     content=excluded.content, importance_score=excluded.importance_score,
                     updated_at=excluded.updated_at, tags=excluded.tags,
                     source=excluded.source, metadata=excluded.metadata
                """,
                (record.memory_id, type_val, record.repository_id,
                 record.title, record.summary, record.content,
                 record.importance_score, record.created_at, now,
                 tags_json, record.source, meta_json),
            )
            # Sync tags table
            self._conn.execute(
                "DELETE FROM memory_tags WHERE memory_id=?", (record.memory_id,)
            )
            for tag in set(record.tags):
                self._conn.execute(
                    "INSERT OR IGNORE INTO memory_tags(memory_id, tag) VALUES(?,?)",
                    (record.memory_id, tag.lower().strip()),
                )
        logger.debug("memory saved", memory_id=record.memory_id, type=type_val)
        return record

    def get(self, memory_id: str) -> MemoryRecord | None:
        """Return a record by ID, or None."""
        with self._lock:
            assert self._conn
            row = self._conn.execute(
                "SELECT * FROM memories WHERE memory_id=?", (memory_id,)
            ).fetchone()
        return self._row_to_record(row) if row else None

    def delete(self, memory_id: str) -> bool:
        """Delete a record. Returns True if deleted, False if not found."""
        with self._lock:
            assert self._conn
            cur = self._conn.execute(
                "DELETE FROM memories WHERE memory_id=?", (memory_id,)
            )
        return cur.rowcount > 0

    def list_all(
        self,
        *,
        memory_type: MemoryType | str | None = None,
        repository_id: str | None = None,
        tags: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
        order_by: str = "created_at DESC",
    ) -> list[MemoryRecord]:
        """Return records with optional filtering."""
        allowed_orders = {
            "created_at DESC", "created_at ASC",
            "importance_score DESC", "importance_score ASC",
            "updated_at DESC",
        }
        if order_by not in allowed_orders:
            order_by = "created_at DESC"

        clauses: list[str] = []
        params:  list[Any] = []

        if memory_type is not None:
            v = memory_type.value if isinstance(memory_type, MemoryType) else memory_type
            clauses.append("type=?")
            params.append(v)
        if repository_id is not None:
            clauses.append("repository_id=?")
            params.append(repository_id)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        if tags:
            # Intersect with memories that have ALL requested tags
            tag_placeholders = ",".join("?" * len(tags))
            tag_filter = f"""
                memory_id IN (
                    SELECT memory_id FROM memory_tags
                    WHERE tag IN ({tag_placeholders})
                    GROUP BY memory_id HAVING COUNT(DISTINCT tag)=?
                )
            """
            where = (where + " AND " + tag_filter) if where else ("WHERE " + tag_filter)
            params.extend(t.lower().strip() for t in tags)
            params.append(len(tags))

        sql = f"SELECT * FROM memories {where} ORDER BY {order_by} LIMIT ? OFFSET ?"
        params += [limit, offset]

        with self._lock:
            assert self._conn
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_record(r) for r in rows]

    def count(self, *, memory_type: MemoryType | str | None = None) -> int:
        """Return total record count, optionally filtered by type."""
        if memory_type is not None:
            v = memory_type.value if isinstance(memory_type, MemoryType) else memory_type
            with self._lock:
                assert self._conn
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM memories WHERE type=?", (v,)
                ).fetchone()
        else:
            with self._lock:
                assert self._conn
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM memories"
                ).fetchone()
        return row[0] if row else 0

    # ── Full-text search ──────────────────────────────────────────────────────

    def fts_search(self, query: str, *, limit: int = 20) -> list[tuple[MemoryRecord, float]]:
        """FTS5 full-text search. Returns (record, bm25_score) pairs."""
        # Escape FTS5 query: wrap in double quotes for phrase safety
        safe_q = query.replace('"', '""')
        sql = """
            SELECT m.*, -bm25(memories_fts) AS score
            FROM memories m
            JOIN memories_fts ON memories_fts.memory_id = m.memory_id
            WHERE memories_fts MATCH ?
            ORDER BY score DESC
            LIMIT ?
        """
        with self._lock:
            assert self._conn
            try:
                rows = self._conn.execute(sql, (f'"{safe_q}"', limit)).fetchall()
            except sqlite3.OperationalError:
                # If FTS query fails (e.g. special chars), fall back to LIKE
                rows = self._conn.execute(
                    """SELECT *, 0.5 AS score FROM memories
                       WHERE title LIKE ? OR summary LIKE ? OR content LIKE ?
                       LIMIT ?""",
                    (f"%{query}%", f"%{query}%", f"%{query}%", limit),
                ).fetchall()
        results = []
        for row in rows:
            rec = self._row_to_record(row)
            score = float(row["score"]) if "score" in row.keys() else 0.5
            results.append((rec, score))
        return results

    # ── Consolidation helpers ─────────────────────────────────────────────────

    def find_duplicates(self, title: str, type_: MemoryType) -> list[MemoryRecord]:
        """Return existing records with the same title and type."""
        type_val = type_.value if isinstance(type_, MemoryType) else type_
        with self._lock:
            assert self._conn
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE title=? AND type=? ORDER BY created_at DESC",
                (title, type_val),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def delete_obsolete(self, *, max_age_days: int = 90, min_importance: float = 0.3) -> int:
        """Delete old low-importance memories. Returns count deleted."""
        cutoff = datetime.now(timezone.utc)
        cutoff_iso = cutoff.replace(
            year=cutoff.year, month=cutoff.month, day=cutoff.day
        ).isoformat()
        # SQLite date arithmetic: created_at older than max_age_days AND importance < threshold
        sql = """
            DELETE FROM memories
            WHERE importance_score < ?
            AND datetime(created_at) <= datetime('now', ?)
        """
        with self._lock:
            assert self._conn
            cur = self._conn.execute(sql, (min_importance, f"-{max_age_days} days"))
        deleted = cur.rowcount
        if deleted:
            logger.info("memory consolidation: deleted obsolete", count=deleted)
        return deleted

    # ── Private helpers ───────────────────────────────────────────────────────

    def _execute_script(self, sql: str) -> None:
        assert self._conn
        self._conn.executescript(sql)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> MemoryRecord:
        d = dict(row)
        # Remove the synthetic 'score' column if present (from FTS join)
        d.pop("score", None)
        try:
            tags = json.loads(d.get("tags", "[]"))
        except (json.JSONDecodeError, TypeError):
            tags = []
        try:
            metadata = json.loads(d.get("metadata", "{}"))
        except (json.JSONDecodeError, TypeError):
            metadata = {}
        try:
            type_ = MemoryType(d.get("type", "knowledge"))
        except ValueError:
            type_ = MemoryType.KNOWLEDGE
        return MemoryRecord(
            memory_id        = d["memory_id"],
            type             = type_,
            repository_id    = d.get("repository_id", ""),
            title            = d.get("title", ""),
            summary          = d.get("summary", ""),
            content          = d.get("content", ""),
            importance_score = float(d.get("importance_score", 0.5)),
            created_at       = d.get("created_at", ""),
            updated_at       = d.get("updated_at", ""),
            tags             = tags,
            source           = d.get("source", ""),
            metadata         = metadata,
        )
