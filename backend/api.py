"""Submit meeting inputs, check their jobs and retrieve completed briefs."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from pydantic import BaseModel, StringConstraints, ValidationError

from backend import db
from pipeline import MAX_MEDIA_BYTES, MAX_TRANSCRIPT_CHARS, MEDIA_TYPES, MeetingResult

app = FastAPI(title="Meeting Brief API", version="0.5.1")

Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00]*$")]
Transcript = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=MAX_TRANSCRIPT_CHARS, pattern=r"^[^\x00]+$"
)]
JobState = Literal["queued", "processing", "completed", "failed"]


class TranscriptSubmission(BaseModel):
    title: Title = ""
    transcript: Transcript


class Submission(BaseModel):
    meeting_id: UUID
    status: Literal["queued"] = "queued"
    status_url: str
    result_url: str


class JobStatus(BaseModel):
    meeting_id: UUID
    status: JobState
    attempts: int
    queued_at: datetime
    updated_at: datetime
    error_message: str | None


class StoredBrief(MeetingResult):
    meeting_id: UUID
    status: Literal["completed"]
    source_type: Literal["transcript", "media"]
    source_filename: str | None
    created_at: datetime
    transcript: str


class MeetingSearchHit(BaseModel):
    meeting_id: UUID
    title: str
    summary: str
    created_at: datetime
    source_type: Literal["transcript", "media"]
    score: float


@app.exception_handler(OperationalError)
def database_unavailable(_request, _error):
    return JSONResponse(status_code=503, content={"detail": "PostgreSQL is unavailable."})


@app.get("/health")
def health() -> dict[str, str]:
    with db.connection() as conn:
        ready = conn.execute("SELECT to_regclass('meeting_jobs') IS NOT NULL AS ready").fetchone()
    if not ready["ready"]:
        raise HTTPException(503, "The database schema has not been initialized.")
    return {"status": "ok"}


def accepted(meeting_id: UUID, response: Response) -> Submission:
    result_url = f"/meetings/{meeting_id}"
    status_url = f"{result_url}/status"
    response.headers["Location"] = status_url
    return Submission(meeting_id=meeting_id, status_url=status_url, result_url=result_url)


@app.post("/meetings/transcript", status_code=status.HTTP_202_ACCEPTED)
def submit_transcript(submission: TranscriptSubmission, response: Response) -> Submission:
    return accepted(db.submit(submission.title, submission.transcript), response)


@app.post(
    "/meetings/transcript/file",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a transcript file",
)
def upload_transcript(
    response: Response,
    file: Annotated[UploadFile, File(description="UTF-8 .txt, .md, .markdown or .json transcript")],
    title: Annotated[Title, Form(description="Optional title overriding the file title")] = "",
) -> Submission:
    """Upload plain text, Markdown, or a JSON object with a transcript string and optional title."""
    filename = Path((file.filename or "").replace("\\", "/"))
    suffix = filename.suffix.lower()
    if suffix not in {".txt", ".md", ".markdown", ".json"}:
        raise HTTPException(415, "Choose a .txt, .md, .markdown or .json transcript file.")

    # JSON can encode a single supplementary Unicode character as two six-byte escapes.
    limit = MAX_TRANSCRIPT_CHARS * 12 + 8192 if suffix == ".json" else MAX_TRANSCRIPT_CHARS * 4 + 3
    if file.size is not None and file.size > limit:
        raise HTTPException(413, "Transcript file is too large.")
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "Transcript file is too large.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(422, "Save the transcript file as UTF-8 and upload it again.") from error

    try:
        if suffix == ".json":
            submission = TranscriptSubmission.model_validate_json(text)
        else:
            submission = TranscriptSubmission(transcript=text)
    except ValidationError as error:
        detail = (
            'Upload a JSON object with a non-empty "transcript" string of at most 100,000 characters '
            'and an optional "title" string.'
            if suffix == ".json"
            else "Provide a valid, non-empty transcript of at most 100,000 characters."
        )
        raise HTTPException(422, detail) from error

    fallback_title = filename.stem.replace("\x00", "").strip()[:200]
    meeting_id = db.submit(title or submission.title or fallback_title, submission.transcript)
    return accepted(meeting_id, response)


@app.post("/meetings/media", status_code=status.HTTP_202_ACCEPTED)
def submit_media(
    response: Response,
    file: Annotated[UploadFile, File(description="Audio or video up to 200 MB")],
    title: Annotated[Title, Form()] = "",
) -> Submission:
    filename = Path((file.filename or "").replace("\\", "/")).name
    if "\x00" in filename or len(filename) > 255:
        raise HTTPException(422, "The recording filename is invalid.")
    if Path(filename).suffix.lower().lstrip(".") not in MEDIA_TYPES:
        raise HTTPException(415, "Choose a supported audio or video format.")
    if file.size is not None and file.size > MAX_MEDIA_BYTES:
        raise HTTPException(413, "Choose a recording up to 200 MB.")
    recording = file.file.read(MAX_MEDIA_BYTES + 1)
    if not recording:
        raise HTTPException(422, "Choose a non-empty recording.")
    if len(recording) > MAX_MEDIA_BYTES:
        raise HTTPException(413, "Choose a recording up to 200 MB.")
    meeting_id = db.submit(title or Path(filename).stem[:200], recording, filename)
    return accepted(meeting_id, response)


@app.get("/meetings/search")
def search_meetings(
    q: Annotated[str, Query(min_length=1, max_length=200, pattern=r"^[^\x00]+$")],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[MeetingSearchHit]:
    """Find completed meetings by title, transcript, summary, decision, task, owner or deadline."""
    query = q.strip()
    if not query:
        raise HTTPException(422, "Enter at least one search term.")
    return [MeetingSearchHit.model_validate(row) for row in db.search(query, limit, offset)]


@app.get("/meetings/{meeting_id}/status")
def meeting_status(meeting_id: UUID) -> JobStatus:
    result = db.status(meeting_id)
    if result is None:
        raise HTTPException(404, "Meeting not found.")
    return JobStatus.model_validate(result)


@app.get("/meetings/{meeting_id}")
def meeting_result(meeting_id: UUID) -> StoredBrief:
    result = db.retrieve(meeting_id)
    if result is None:
        raise HTTPException(404, "Meeting not found.")
    if result["status"] != "completed":
        raise HTTPException(409, {
            "status": result["status"],
            "status_url": f"/meetings/{meeting_id}/status",
        })
    return StoredBrief.model_validate(result)
