"""Run the existing pipeline in a separate process using PostgreSQL jobs."""

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Event

from groq import APIConnectionError, APIStatusError
from psycopg import Error as DatabaseError

from backend import db
from jobs import process_meeting
from pipeline import MeetingError

logger = logging.getLogger(__name__)


def error_message(error: Exception) -> str:
    if isinstance(error, MeetingError):
        return str(error)
    if isinstance(error, APIConnectionError):
        return "Could not reach Groq. Try submitting the meeting again."
    if isinstance(error, APIStatusError):
        return {
            401: "Groq rejected the worker's API key.",
            403: "The Groq project does not have access to this request.",
            429: "Groq rate or quota limit reached. Try later or submit shorter sections.",
        }.get(error.status_code, f"Groq returned HTTP {error.status_code}.")
    return "Meeting processing failed. Check the worker log and try again."


def run_job(executor: ThreadPoolExecutor, job: db.ClaimedMeeting, api_key: str) -> None:
    future = executor.submit(process_meeting, api_key, job.source, job.title, job.filename, Event())
    while not wait([future], timeout=30).done:
        try:
            renewed = db.renew(job)
        except DatabaseError as error:
            logger.warning("Could not renew the meeting lease: %s", type(error).__name__)
            continue
        if not renewed:
            logger.warning("Lost the lease for meeting %s", job.meeting_id)
            wait([future])
            return
    try:
        result, transcript = future.result()
    except Exception as error:
        logger.warning("Meeting %s failed: %s", job.meeting_id, type(error).__name__)
        acknowledged = db.fail(job, error_message(error))
    else:
        acknowledged = db.complete(job, result, transcript)
    if not acknowledged:
        logger.warning("The lease expired before meeting %s could be saved", job.meeting_id)


def main() -> None:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Set GROQ_API_KEY before starting the meeting worker.")
    logging.basicConfig(level=logging.INFO)
    logger.info("Watching for meeting jobs")
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="meeting-pipeline") as executor:
        while True:
            try:
                job = db.claim()
                if job is not None:
                    logger.info("Processing meeting %s", job.meeting_id)
                    run_job(executor, job, api_key)
                    continue
            except DatabaseError as error:
                logger.warning("PostgreSQL operation failed: %s", type(error).__name__)
            time.sleep(2)


if __name__ == "__main__":
    main()
