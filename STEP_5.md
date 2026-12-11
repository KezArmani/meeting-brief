# Step 5 · Search completed meetings

The API-connected Streamlit app submits meetings to the same FastAPI endpoints you tested in Step 4. PostgreSQL stores the completed results and makes them available from the **Search meetings** tab, including after a page refresh or server restart with the same database.

## Start the updated project

Stop the previous Compose run with **Ctrl+C**. Extract the Step 5 ZIP and open PowerShell in its `meeting_brief` folder. With Docker Desktop running, enter your key at the hidden prompt and start the services:

```powershell
$secret = Read-Host "Groq API key" -AsSecureString
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
docker compose up --build
```

Open [Meeting Brief](http://127.0.0.1:8501) or the [FastAPI interactive docs](http://127.0.0.1:8000/docs). Streamlit submits to FastAPI, and the worker reads the Groq key from its environment.

To keep Step 4's meeting records, use the same Docker Compose project name and its existing PostgreSQL volume. The default project name is normally the project folder name, `meeting_brief`. If you used a custom Compose project name, use it again with `docker compose -p YOUR_PROJECT up --build`. The initialization service indexes completed records from that database on startup.

If you run PostgreSQL on Windows without Docker, follow the [Step 4 manual startup](STEP_4.md#use-an-existing-postgresql-installation), including `py -m backend.db` to update the schema. Start the frontend from a third window with `py -m pip install -r requirements.txt` and `py -m streamlit run api_app.py`.

## Test the two paths with your Groq key

| Path | What to submit | What to check |
|---|---|---|
| Transcript | In **New meeting**, upload `samples/customer-portal-launch.md` and set the title to **Customer Portal Launch Transcript**. | The brief shows a Monday launch for 50 existing customers, and Ben is to send Leah the list by Friday noon. |
| Recording | Upload the original `01-customer-portal-launch.mp3` and set the title to **Customer Portal Launch Recording**. An MP4 with the meeting audio works through the same endpoint. | Open **View source transcript**. Compare the assigned action and deadline with the text-based brief. |
| Search | After both jobs complete, open **Search meetings** and enter `Customer Portal Launch`. Then try `Ben "Friday noon"`. | The title query finds both briefs. The owner and deadline query finds each brief that captured those terms. Use **Open brief** to inspect a result. |

To see the raw API, expand **GET /meetings/search**, click **Try it out**, enter your search in `q`, and click **Execute**. The results contain each meeting's ID, title, summary, source type, creation time and rank score. Use the ID with **GET /meetings/{meeting_id}** to see the complete stored brief.

## How PostgreSQL searches

Search looks at the title, summary, transcript, decisions, action item text, owners and deadlines. PostgreSQL indexes the combined text with a GIN index and gives title and brief matches more weight than transcript matches. The query uses English word stemming, so `roster` and `rosters` can match the same content. Quote a phrase to search for adjacent words. A search can match words across different parts of a meeting, so open the brief to confirm a specific person and deadline belong to the same action.

The endpoint returns 20 matches by default. Use `limit` and `offset` to page through longer sets in the API. Streamlit shows up to 50 results per search. Queued, processing and failed jobs are outside searchable history.

## Verification

Transcript, MP3 and MP4 submissions went through the HTTP API, a separate worker process and PostgreSQL 16. The media files passed through FFmpeg and the Groq SDK was tested with simulated transcription and extraction responses. Checks covered retrieval, search across all indexed fields, older record backfill, pagination and exclusion of unfinished jobs. Streamlit submission, status and search were tested with simulated API responses. Use the two real project inputs above to verify the live Groq results.
