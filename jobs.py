"""Local background jobs for meeting transcription and extraction."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
from threading import BoundedSemaphore, Event

from groq import Groq

from pipeline import MeetingError, MeetingResult, summarize_transcript, transcribe_media


@dataclass
class MeetingJob:
    future: Future[tuple[MeetingResult, str]]
    extracting: Event

    @property
    def phase(self) -> str:
        if not self.future.running() and not self.future.done():
            return "Queued for a worker"
        if self.extracting.is_set():
            return "Extracting the summary, decisions and actions"
        return "Preparing and transcribing the recording with Whisper"


class MeetingWorker:
    def __init__(self) -> None:
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="meeting")
        self.slots = BoundedSemaphore(4)

    def submit(
        self,
        api_key: str,
        source: str | bytes,
        title: str,
        filename: str = "",
    ) -> MeetingJob:
        if not self.slots.acquire(blocking=False):
            raise MeetingError("The meeting queue is full. Try again when a job finishes.")
        extracting = Event()
        if isinstance(source, str):
            extracting.set()
        try:
            future = self.executor.submit(
                process_meeting, api_key, source, title, filename, extracting
            )
        except Exception:
            self.slots.release()
            raise
        future.add_done_callback(lambda _: self.slots.release())
        return MeetingJob(future, extracting)


def process_meeting(
    api_key: str,
    source: str | bytes,
    title: str,
    filename: str,
    extracting: Event,
) -> tuple[MeetingResult, str]:
    with Groq(api_key=api_key, timeout=90, max_retries=1) as client:
        if isinstance(source, bytes):
            transcript = transcribe_media(client, BytesIO(source), filename)
        else:
            transcript = source
        extracting.set()
        return summarize_transcript(client, transcript, title), transcript
