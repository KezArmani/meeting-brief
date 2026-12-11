"""Streamlit front end for the meeting briefing pipeline."""

import os
from pathlib import Path

import streamlit as st
from groq import APIConnectionError, APIStatusError

from brief_view import render_brief
from jobs import MeetingWorker
from pipeline import MAX_MEDIA_BYTES, MAX_TRANSCRIPT_CHARS, MEDIA_TYPES, MeetingError


@st.cache_resource
def worker() -> MeetingWorker:
    return MeetingWorker()


@st.fragment(run_every=1)
def show_job_status() -> None:
    job = st.session_state["meeting_job"]
    if not job.future.done():
        st.info(job.phase + "…")
        return

    del st.session_state["meeting_job"]
    try:
        st.session_state["brief"] = job.future.result()
    except MeetingError as error:
        st.session_state["job_error"] = str(error)
    except APIConnectionError:
        st.session_state["job_error"] = "Could not reach Groq. Check your connection and try again."
    except APIStatusError as error:
        messages = {
            401: "Groq rejected the API key. Check the key in the sidebar.",
            403: "This Groq project does not have access to this request.",
            429: "Groq reached your rate or quota limit. Try later or use shorter sections.",
        }
        st.session_state["job_error"] = messages.get(
            error.status_code,
            f"Groq returned HTTP {error.status_code}. Check Groq's dashboard for details.",
        )
    except Exception:
        st.session_state["job_error"] = "Meeting processing failed. Try submitting the input again."
    st.rerun()


st.set_page_config(page_title="Meeting Brief", layout="wide")
st.title("Meeting Brief")
st.caption("Turn a recording or transcript into a summary, decisions and assigned actions.")

with st.sidebar:
    st.header("Groq connection")
    configured_key = os.getenv("GROQ_API_KEY", "").strip()
    if configured_key:
        st.success("Using your GROQ_API_KEY environment variable.")
    api_key = configured_key or st.text_input("Groq API key", type="password").strip()
    st.caption("The selected audio or transcript is sent to Groq for processing.")

mode = st.radio(
    "Meeting input",
    ("Upload audio or video", "Upload a transcript", "Paste a transcript"),
    horizontal=True,
)

with st.form("meeting_input"):
    title = st.text_input("Meeting title (optional)", max_chars=200)
    if mode == "Upload audio or video":
        upload = st.file_uploader("Recording", type=MEDIA_TYPES)
        st.caption("Up to 200 MB and two hours. Video is processed from its audio track.")
    elif mode == "Upload a transcript":
        upload = st.file_uploader("Transcript file", type=("txt", "md"))
    else:
        pasted_transcript = st.text_area("Meeting transcript", height=220)
    submitted = st.form_submit_button(
        "Generate meeting brief", type="primary", disabled="meeting_job" in st.session_state
    )

if submitted and "meeting_job" not in st.session_state:
    st.session_state.pop("job_error", None)
    if not api_key:
        st.error("Enter your Groq API key in the sidebar.")
    else:
        try:
            filename = ""
            if mode == "Paste a transcript":
                source = pasted_transcript
            elif upload is None:
                raise MeetingError("Select a file to process.")
            elif mode == "Upload a transcript":
                if upload.size > 400_003:
                    raise MeetingError("Upload a transcript of up to 100,000 characters.")
                source = upload.getvalue().decode("utf-8-sig")
            else:
                if not 0 < upload.size <= MAX_MEDIA_BYTES:
                    raise MeetingError("Choose a non-empty audio or video file up to 200 MB.")
                filename = upload.name
                title = title.strip() or Path(filename).stem
                source = upload.getvalue()
            if isinstance(source, str):
                source = source.strip()
                if not source or len(source) > MAX_TRANSCRIPT_CHARS:
                    raise MeetingError("Provide a transcript of 1 to 100,000 characters.")

            st.session_state["meeting_job"] = worker().submit(api_key, source, title, filename)
            st.session_state.pop("brief", None)
            st.rerun()
        except UnicodeDecodeError:
            st.error("Save the transcript as UTF-8 text and upload it again.")
        except MeetingError as error:
            st.error(str(error))

if "meeting_job" in st.session_state:
    show_job_status()

if "job_error" in st.session_state:
    st.error(st.session_state["job_error"])

if "brief" in st.session_state:
    result, transcript = st.session_state["brief"]
    st.divider()
    render_brief(result.model_dump(), transcript, "local")
