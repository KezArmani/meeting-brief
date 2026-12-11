"""PostgreSQL transactions for submission, processing and retrieval."""

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from psycopg import connect
from psycopg.rows import dict_row

from pipeline import MeetingResult

MAX_ATTEMPTS = 3
LEASE_SECONDS = 120


def connection():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL before starting the backend.")
    return connect(url, row_factory=dict_row, connect_timeout=5)


def initialize() -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connection() as conn:
        conn.execute(schema)


def submit(title: str, source: str | bytes, filename: str | None = None) -> UUID:
    meeting_id = uuid4()
    is_media = isinstance(source, bytes)
    with connection() as conn:
        conn.execute(
            """INSERT INTO meetings (id, source_type, source_filename, title, transcript)
            VALUES (%s, %s, %s, %s, %s)""",
            (meeting_id, "media" if is_media else "transcript", filename, title,
             None if is_media else source),
        )
        conn.execute("INSERT INTO meeting_jobs (meeting_id) VALUES (%s)", (meeting_id,))
        if is_media:
            conn.execute(
                "INSERT INTO meeting_media (meeting_id, content) VALUES (%s, %b)",
                (meeting_id, source),
            )
    return meeting_id


def status(meeting_id: UUID) -> dict | None:
    with connection() as conn:
        return conn.execute(
            """SELECT meeting_id, status, attempts, queued_at, updated_at, error_message
            FROM meeting_jobs WHERE meeting_id = %s""",
            (meeting_id,),
        ).fetchone()


def retrieve(meeting_id: UUID) -> dict | None:
    with connection() as conn:
        return conn.execute(
            """
            SELECT m.id AS meeting_id, m.source_type, m.source_filename, m.created_at, j.status,
                   CASE WHEN j.status = 'completed' THEN m.transcript END AS transcript,
                   m.title, m.summary,
                   COALESCE((
                       SELECT json_agg(d.description ORDER BY d.position)
                       FROM meeting_decisions d WHERE d.meeting_id = m.id
                   ), '[]'::json) AS decisions,
                   COALESCE((
                       SELECT json_agg(
                           json_build_object('task', a.task, 'owner', a.owner, 'due', a.due)
                           ORDER BY a.position
                       )
                       FROM meeting_action_items a WHERE a.meeting_id = m.id
                   ), '[]'::json) AS action_items
            FROM meetings m JOIN meeting_jobs j ON j.meeting_id = m.id
            WHERE m.id = %s
            """,
            (meeting_id,),
        ).fetchone()


def search(query: str, limit: int, offset: int) -> list[dict]:
    with connection() as conn:
        return conn.execute(
            """
            SELECT m.id AS meeting_id, m.title, m.summary, m.created_at, m.source_type,
                   ts_rank(m.search_document, term.query, 32) AS score
            FROM meetings m
            JOIN meeting_jobs j ON j.meeting_id = m.id
            CROSS JOIN (SELECT websearch_to_tsquery('english', %s) AS query) AS term
            WHERE j.status = 'completed' AND m.search_document @@ term.query
            ORDER BY score DESC, m.created_at DESC, m.id
            LIMIT %s OFFSET %s
            """,
            (query, limit, offset),
        ).fetchall()


@dataclass(frozen=True)
class ClaimedMeeting:
    meeting_id: UUID
    lease_token: UUID
    title: str
    source: str | bytes
    filename: str


def claim() -> ClaimedMeeting | None:
    token = uuid4()
    with connection() as conn:
        conn.execute(
            """WITH expired AS (
                UPDATE meeting_jobs
                SET status = 'failed', updated_at = now(), lease_token = NULL, lease_until = NULL,
                    error_message = 'Processing was interrupted too many times. Submit the meeting again.'
                WHERE status = 'processing' AND lease_until <= now() AND attempts >= %s
                RETURNING meeting_id
            )
            DELETE FROM meeting_media WHERE meeting_id IN (SELECT meeting_id FROM expired)""",
            (MAX_ATTEMPTS,),
        )
        row = conn.execute(
            """WITH next_job AS (
                SELECT meeting_id FROM meeting_jobs
                WHERE status = 'queued'
                    OR (status = 'processing' AND lease_until <= now() AND attempts < %s)
                ORDER BY queued_at, meeting_id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE meeting_jobs j
            SET status = 'processing', attempts = attempts + 1, updated_at = now(),
                lease_token = %s, lease_until = now() + make_interval(secs => %s)
            FROM next_job WHERE j.meeting_id = next_job.meeting_id
            RETURNING j.meeting_id""",
            (MAX_ATTEMPTS, token, LEASE_SECONDS),
        ).fetchone()
        if row is None:
            return None
        meeting_id = row["meeting_id"]
        meeting = conn.execute(
            """SELECT m.title, m.transcript, m.source_filename, b.content
            FROM meetings m LEFT JOIN meeting_media b ON b.meeting_id = m.id
            WHERE m.id = %s""",
            (meeting_id,),
            binary=True,
        ).fetchone()
        return ClaimedMeeting(
            meeting_id, token, meeting["title"],
            meeting["content"] if meeting["source_filename"] is not None else meeting["transcript"],
            meeting["source_filename"] or "",
        )


def renew(job: ClaimedMeeting) -> bool:
    with connection() as conn:
        return conn.execute(
            """UPDATE meeting_jobs SET lease_until = now() + make_interval(secs => %s),
                updated_at = now()
            WHERE meeting_id = %s AND status = 'processing' AND lease_token = %s
                AND lease_until > now()""",
            (LEASE_SECONDS, job.meeting_id, job.lease_token),
        ).rowcount == 1


def _close_job(conn, job: ClaimedMeeting, status_value: str, error: str | None) -> bool:
    return conn.execute(
        """UPDATE meeting_jobs SET status = %s, error_message = %s, updated_at = now(),
                lease_token = NULL, lease_until = NULL
        WHERE meeting_id = %s AND status = 'processing' AND lease_token = %s
            AND lease_until > now()""",
        (status_value, error, job.meeting_id, job.lease_token),
    ).rowcount == 1


def complete(job: ClaimedMeeting, result: MeetingResult, transcript: str) -> bool:
    meeting_id = job.meeting_id
    with connection() as conn, conn.cursor() as cur:
        if not _close_job(conn, job, "completed", None):
            return False
        conn.execute(
            "UPDATE meetings SET title = %s, transcript = %s, summary = %s WHERE id = %s",
            (result.title, transcript, result.summary, meeting_id),
        )
        cur.executemany(
            "INSERT INTO meeting_decisions (meeting_id, position, description) VALUES (%s, %s, %s)",
            [(meeting_id, index, decision) for index, decision in enumerate(result.decisions, 1)],
        )
        cur.executemany(
            """INSERT INTO meeting_action_items (meeting_id, position, task, owner, due)
            VALUES (%s, %s, %s, %s, %s)""",
            [(meeting_id, index, item.task, item.owner, item.due)
             for index, item in enumerate(result.action_items, 1)],
        )
        conn.execute(
            "UPDATE meetings SET search_document = build_meeting_search_document(id) WHERE id = %s",
            (meeting_id,),
        )
        conn.execute("DELETE FROM meeting_media WHERE meeting_id = %s", (meeting_id,))
    return True


def fail(job: ClaimedMeeting, error: str) -> bool:
    with connection() as conn:
        if not _close_job(conn, job, "failed", error):
            return False
        conn.execute("DELETE FROM meeting_media WHERE meeting_id = %s", (job.meeting_id,))
    return True


if __name__ == "__main__":
    initialize()
