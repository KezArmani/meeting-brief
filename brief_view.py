"""Render a meeting brief in either Streamlit interface."""

import json

import streamlit as st


def render_brief(brief: dict, transcript: str, key: str) -> None:
    st.header(brief["title"])
    st.subheader("Summary")
    st.text(brief["summary"])

    decisions, actions = st.columns([1, 2])
    with decisions:
        st.subheader("Decisions")
        if brief["decisions"]:
            for decision in brief["decisions"]:
                st.text("• " + decision)
        else:
            st.caption("No confirmed decisions found.")
    with actions:
        st.subheader("Action items")
        if brief["action_items"]:
            st.dataframe(
                [
                    {
                        "Task": action["task"],
                        "Assigned to": action["owner"] or "Unassigned",
                        "Deadline": action["due"] or "Not stated",
                    }
                    for action in brief["action_items"]
                ],
                hide_index=True,
            )
        else:
            st.caption("No action items found.")

    with st.expander("View source transcript"):
        st.text(transcript)

    meeting_fields = ("title", "summary", "decisions", "action_items")
    downloadable = {field: brief[field] for field in meeting_fields}
    json_column, transcript_column = st.columns(2)
    json_column.download_button(
        "Download brief JSON", json.dumps(downloadable, ensure_ascii=False, indent=2),
        file_name="meeting-brief.json", mime="application/json", key=f"{key}-json",
    )
    transcript_column.download_button(
        "Download transcript", transcript,
        file_name="transcript.txt", mime="text/plain", key=f"{key}-transcript",
    )
