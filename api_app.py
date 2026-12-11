"""Streamlit interface for the FastAPI worker and searchable history."""

import os

import httpx
import streamlit as st

from brief_view import render_brief
from pipeline import MAX_TRANSCRIPT_CHARS, MEDIA_TYPES

API_URL = os.getenv("MEETING_API_URL", "http://127.0.0.1:8000").rstrip("/")


class RequestError(Exception):
    """A request cannot complete or a submission needs correction."""


def api_request(method: str, path: str, **kwargs):
    try:
        response = httpx.request(method, API_URL + path, timeout=60, **kwargs)
    except httpx.RequestError as error:
        raise RequestError("Could not reach the Meeting Brief API. Check that it is running.") from error
    if response.is_error:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        raise RequestError(
            detail if isinstance(detail, str) else f"The API returned HTTP {response.status_code}."
        )
    return response.json()


@st.fragment(run_every=2)
def watch_job() -> None:
    job = st.session_state["pending_meeting"]
    try:
        status = api_request("GET", job["status_url"])
        if status["status"] in ("queued", "processing"):
            st.info(f'Meeting status: {status["status"]}')
            st.caption(f'Meeting ID: {job["meeting_id"]}')
            return
        if status["status"] == "completed":
            st.session_state["latest_brief"] = api_request("GET", job["result_url"])
        else:
            st.session_state["submit_error"] = status.get("error_message") or "Meeting processing failed."
    except RequestError as error:
        st.warning(str(error))
        return
    del st.session_state["pending_meeting"]
    st.rerun()


def submission_tab() -> None:
    mode = st.radio(
        "Meeting input",
        ("Upload audio or video", "Upload a transcript", "Paste a transcript"),
        horizontal=True,
    )
    with st.form("submit_meeting"):
        title = st.text_input("Meeting title (optional)", max_chars=200)
        if mode == "Paste a transcript":
            text = st.text_area("Meeting transcript", height=220, max_chars=MAX_TRANSCRIPT_CHARS)
        elif mode == "Upload a transcript":
            upload = st.file_uploader("Transcript file", type=["txt", "md"])
        else:
            upload = st.file_uploader("Recording", type=MEDIA_TYPES)
            st.caption("Up to 200 MB and two hours. Videos are processed from the audio track.")
        sent = st.form_submit_button(
            "Generate meeting brief", type="primary", disabled="pending_meeting" in st.session_state
        )
    if sent and "pending_meeting" not in st.session_state:
        st.session_state.pop("submit_error", None)
        try:
            if mode == "Upload audio or video":
                if upload is None:
                    raise RequestError("Select an audio or video file.")
                upload.seek(0)
                job = api_request(
                    "POST", "/meetings/media",
                    files={"file": (upload.name, upload, upload.type)}, data={"title": title},
                )
            else:
                if mode == "Upload a transcript":
                    if upload is None:
                        raise RequestError("Select a text or Markdown file.")
                    if upload.size > MAX_TRANSCRIPT_CHARS * 4 + 3:
                        raise RequestError("Choose a transcript of up to 100,000 characters.")
                    text = upload.getvalue().decode("utf-8-sig")
                if not 0 < len(text.strip()) <= MAX_TRANSCRIPT_CHARS:
                    raise RequestError("Provide a transcript of 1 to 100,000 characters.")
                job = api_request(
                    "POST", "/meetings/transcript", json={"title": title, "transcript": text}
                )
            st.session_state["pending_meeting"] = job
            st.session_state.pop("latest_brief", None)
            st.rerun()
        except UnicodeDecodeError:
            st.error("Save the transcript as UTF-8 and upload it again.")
        except RequestError as error:
            st.error(str(error))
    if "pending_meeting" in st.session_state:
        watch_job()
    if "submit_error" in st.session_state:
        st.error(st.session_state["submit_error"])
    if brief := st.session_state.get("latest_brief"):
        st.success("Meeting brief saved.")
        st.caption(f'Meeting ID: {brief["meeting_id"]}')
        render_brief(brief, brief["transcript"], "submitted")


def search_tab() -> None:
    with st.form("search_meetings"):
        query = st.text_input(
            "Search completed meetings", max_chars=200, placeholder='Ben or "Friday noon"'
        )
        searched = st.form_submit_button("Search", type="primary")
    if searched:
        st.session_state.pop("search_hits", None)
        st.session_state.pop("chosen_brief", None)
        if not query.strip():
            st.error("Enter a search term.")
        else:
            try:
                st.session_state["search_hits"] = api_request(
                    "GET", "/meetings/search", params={"q": query, "limit": 50}
                )
            except RequestError as error:
                st.error(str(error))
    hits = st.session_state.get("search_hits")
    if hits == []:
        st.info("No completed meetings match your search.")
    for hit in hits or []:
        with st.container(border=True):
            st.subheader(hit["title"])
            st.caption(f'{hit["created_at"][:10]} · {hit["source_type"].capitalize()}')
            st.text(hit["summary"])
            if st.button("Open brief", key=f'open-{hit["meeting_id"]}'):
                try:
                    st.session_state["chosen_brief"] = api_request(
                        "GET", f'/meetings/{hit["meeting_id"]}'
                    )
                except RequestError as error:
                    st.error(str(error))
    if brief := st.session_state.get("chosen_brief"):
        st.divider()
        render_brief(brief, brief["transcript"], "search")


st.set_page_config(page_title="Meeting Brief", layout="wide")
st.title("Meeting Brief")
submit, search = st.tabs(["New meeting", "Search meetings"])
with submit:
    submission_tab()
with search:
    search_tab()
