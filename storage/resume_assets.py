"""SQLite persistence for resume assets."""

from __future__ import annotations

import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal


DEFAULT_USER_ID = "default"
DB_PATH_ENV = "JOB_AGENT_DB_PATH"


@dataclass(frozen=True)
class ResumeVersion:
    id: str
    resume_id: str
    version_no: int
    source_type: str
    markdown: str
    file_path: str | None
    created_at: str


def _db_path() -> str:
    return os.getenv(DB_PATH_ENV, "job_agent.db")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _connect() -> sqlite3.Connection:
    Path(_db_path()).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS resumes (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL UNIQUE,
            current_version_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS resume_versions (
            id TEXT PRIMARY KEY,
            resume_id TEXT NOT NULL,
            version_no INTEGER NOT NULL,
            source_type TEXT NOT NULL CHECK (source_type IN ('original', 'optimized')),
            markdown TEXT NOT NULL,
            file_path TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (resume_id, version_no),
            FOREIGN KEY (resume_id) REFERENCES resumes(id)
        );

        """
    )
    conn.commit()


def _get_or_create_resume_id(conn: sqlite3.Connection, user_id: str) -> str:
    row = conn.execute(
        "SELECT id FROM resumes WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row:
        return str(row["id"])

    resume_id = _new_id("resume")
    now = _now()
    conn.execute(
        """
        INSERT INTO resumes (id, user_id, current_version_id, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?)
        """,
        (resume_id, user_id, now, now),
    )
    return resume_id


def _next_version_no(conn: sqlite3.Connection, resume_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(version_no), 0) + 1 AS next_no "
        "FROM resume_versions WHERE resume_id = ?",
        (resume_id,),
    ).fetchone()
    return int(row["next_no"])


def _insert_resume_version(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    source_type: Literal["original", "optimized"],
    markdown: str,
    file_path: str | None,
) -> ResumeVersion:
    resume_id = _get_or_create_resume_id(conn, user_id)
    version_id = _new_id("resume_version")
    version_no = _next_version_no(conn, resume_id)
    now = _now()
    conn.execute(
        """
        INSERT INTO resume_versions (
            id, resume_id, version_no, source_type, markdown, file_path, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (version_id, resume_id, version_no, source_type, markdown, file_path, now),
    )
    conn.execute(
        """
        UPDATE resumes
        SET current_version_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (version_id, now, resume_id),
    )
    return ResumeVersion(
        id=version_id,
        resume_id=resume_id,
        version_no=version_no,
        source_type=source_type,
        markdown=markdown,
        file_path=file_path,
        created_at=now,
    )


def save_original_resume_version(
    *,
    user_id: str = DEFAULT_USER_ID,
    file_path: str,
    markdown: str,
) -> ResumeVersion:
    """Save a newly uploaded and parsed resume as the current original version."""

    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        version = _insert_resume_version(
            conn,
            user_id=user_id,
            source_type="original",
            markdown=markdown,
            file_path=file_path,
        )
        conn.commit()
        return version


def commit_optimized_resume_version(
    *,
    user_id: str = DEFAULT_USER_ID,
    markdown: str,
) -> ResumeVersion:
    """Commit a user-accepted optimized resume as the current version."""

    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        version = _insert_resume_version(
            conn,
            user_id=user_id,
            source_type="optimized",
            markdown=markdown,
            file_path=None,
        )
        conn.commit()
        return version


def get_current_resume_version(
    *,
    user_id: str = DEFAULT_USER_ID,
) -> ResumeVersion | None:
    """Return the current resume version for a user, if one exists."""

    with _connect() as conn:
        row = conn.execute(
            """
            SELECT
                rv.id,
                rv.resume_id,
                rv.version_no,
                rv.source_type,
                rv.markdown,
                rv.file_path,
                rv.created_at
            FROM resumes r
            JOIN resume_versions rv ON rv.id = r.current_version_id
            WHERE r.user_id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    return ResumeVersion(
        id=str(row["id"]),
        resume_id=str(row["resume_id"]),
        version_no=int(row["version_no"]),
        source_type=str(row["source_type"]),
        markdown=str(row["markdown"]),
        file_path=str(row["file_path"]) if row["file_path"] else None,
        created_at=str(row["created_at"]),
    )
