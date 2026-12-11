# Meeting Brief

A local Streamlit prototype for the meeting-summary project. The app accepts audio, video, a UTF-8 text file, or pasted text. It displays a summary, confirmed decisions, and action items with owners and deadlines. It offers downloads for both the brief JSON and the source transcript.

## 1. Start the app on Windows

Extract the ZIP and open PowerShell in the `meeting_brief` folder. Run these commands using Python 3.10 or newer:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the local URL printed in the terminal. Paste your Groq API key in the sidebar's masked field, or set `GROQ_API_KEY` in your environment. The Python dependencies include a bundled FFmpeg executable on supported platforms. If a package cannot find FFmpeg, install it on your system and set `IMAGEIO_FFMPEG_EXE` to its full executable path.

## 2. Make the first LLM call

Use the app first or open `step_2_groq.ipynb` in Jupyter using a kernel with the installed packages. To test the app with the same example:

1. Select **Upload a transcript** and choose `samples/customer-portal-launch.md`.
2. Enter **Customer Portal Launch** as the title and click **Generate meeting brief**.
3. Compare the result with `samples/meeting-minutes.json`. Confirm the launch is limited to 50 existing customers on Monday and that Ben sends Leah the customer list by Friday noon.

The reference file is used for checking outputs. The app sends only the chosen transcript and extraction instructions to the LLM.

## 3. Process a recording in the background

1. Select **Upload audio or video** and choose your original `01-customer-portal-launch.mp3` or a video containing that meeting.
2. Click **Generate meeting brief**. The status shows whether the job is queued, transcribing, or extracting the brief. The button is disabled while your job runs.
3. When the brief appears, expand **View source transcript** and inspect Whisper's output. Compare the brief with the one from the supplied script. If Ben's assignment differs, check whether the transcript contains Ben's name and the Friday noon deadline.

In `jobs.py`, the Streamlit form submits the work to a local worker thread. The worker runs the existing pipeline and returns a Python `Future`, an object that gives the app access to the result when the job finishes. Streamlit checks the status once a second while the job is active. Text inputs go straight to extraction. Jobs and results are held in memory, so keep the browser tab and Streamlit process open while the recording is processed.

Supported recording uploads include MP3, WAV, M4A, FLAC, OGG, MP4, MOV, MKV and WebM, up to 200 MB and two hours. FFmpeg extracts the first audio track to mono WAV chunks of approximately eight minutes. Groq-hosted Whisper transcribes the chunks. The app processes text longer than 10,000 characters in sections and merges the drafts. The limits are 100,000 transcript characters and 16,000 characters of section briefs for the merge. Groq rate or quota limits can affect long meetings. Whisper in this setup has no speaker labels. Names in a recording can be transcribed when spoken, but ambiguous ownership should remain unassigned.

## 4. Run the FastAPI and PostgreSQL backend

See [the Step 4 walkthrough](STEP_4.md) to start PostgreSQL, submit a meeting to FastAPI, follow the background job, and retrieve the stored result. The FastAPI worker reuses the same Groq and Whisper pipeline as the Streamlit app.

## 5. Search and test submissions

See [the Step 5 walkthrough](STEP_5.md) for the searchable Streamlit app, the search endpoint and the transcript and recording checks. Compose serves the new app through `api_app.py`. You can still run the earlier local prototype with `streamlit run app.py`.

## 6. Evaluate the five meetings

See [the Step 6 walkthrough](STEP_6.md) to run both input paths, review the briefs, and generate the evaluation report. The five recordings, source scripts and draft references are included.

## How the pieces fit

```mermaid
flowchart TD
    S["Streamlit"] --> W["Background worker"]
    W --> I{"Input type"}
    I -->|Audio or video| M["FFmpeg and Whisper"]
    I -->|Text| G["Groq structured extraction"]
    M --> G
    G --> P["Pydantic validation"]
    P --> B["Meeting brief and downloads"]
```

`pipeline.py` contains the transcription and extraction functions. `app.py` handles input, status and display. The notebook calls the same extraction function. The app retains the last brief for the active browser session.
