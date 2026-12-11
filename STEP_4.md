# Step 4 · FastAPI and PostgreSQL

Start here to run the backend independently of the Streamlit prototype. FastAPI accepts an input, commits a job to PostgreSQL and responds with a meeting ID. A separate worker process runs FFmpeg, Whisper and Groq as needed. You can use the ID in a new browser session or after restarting the services.

## Start the services on Windows

Start Docker Desktop, extract the ZIP, and open PowerShell in the `meeting_brief` folder. Enter your Groq key in the first command's hidden prompt. These commands work in Windows PowerShell 5.1 and newer:

```powershell
$secret = Read-Host "Groq API key" -AsSecureString
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
docker compose up --build
```

Leave this window open and use [FastAPI interactive docs](http://127.0.0.1:8000/docs) from your browser. The worker receives the key through its environment. The API and PostgreSQL services do not require the Groq key. The included Compose configuration publishes the API on localhost and keeps its development database on the private Compose network. The demo has no API user accounts or authentication.

To restart later, rerun the commands in the same project folder. The named PostgreSQL volume retains the database across normal stops. `docker compose down -v` removes that database.

## Make your first calls

1. Open the interactive docs, expand **POST /meetings/transcript**, and click **Try it out**. Supply a title and your transcript in the JSON request. For a one-line test use:

   ```json
   {
     "title": "Customer Portal Launch",
     "transcript": "Maya: We agreed to launch the portal to 50 existing customers on Monday. Ben, send Leah the customer list by Friday noon. Ben: I'll do it."
   }
   ```

   Click **Execute**. HTTP **202 Accepted** means the submission and queued job were committed. Copy the returned `meeting_id`.
2. Use **GET /meetings/{meeting_id}/status** with that ID. The job may go from `queued` to `processing` to `completed` before you see every state. A failed job returns `failed` with an `error_message`.
3. Once the job completes, use **GET /meetings/{meeting_id}**. It returns the stored transcript, summary, decisions and action items. Check for the limited Monday launch and **Ben** sending **Leah** the list by **Friday noon**. The endpoint returns **409 Conflict** if there is no completed brief and **404** for an unknown ID.
4. Test **POST /meetings/media** with your original MP3 or a video. It accepts a multipart upload and an optional title. Follow the returned ID through the same status and result endpoints.

## Read the database schema

The SQL is in `backend/schema.sql`.

| Table | What it stores |
|---|---|
| `meetings` | The meeting ID, source details, title, transcript and summary |
| `meeting_jobs` | One processing job per meeting, with status, attempt count and a time-limited worker claim |
| `meeting_media` | Uploaded audio or video bytes held while the job needs them |
| `meeting_decisions` | One ordered row per confirmed decision |
| `meeting_action_items` | One ordered row per task, with nullable owner and deadline |

When a worker claims a job, PostgreSQL skips rows another worker is locking. The worker also receives a lease token and renews that claim while processing. An interrupted job can be picked up again after its claim expires, up to three interrupted attempts. Only the worker with the active claim can commit the brief. The result, its decisions and actions, and job completion are committed together. Temporary recording bytes are removed on completion or terminal failure. The transcript and brief remain stored.

```mermaid
sequenceDiagram
    participant U as API client
    participant A as FastAPI
    participant P as PostgreSQL
    participant W as Worker
    U->>A: Submit transcript or media
    A->>P: Store input and queued job
    A-->>U: 202 and meeting ID
    W->>P: Claim job
    Note over W: Run meeting pipeline
    W->>P: Commit brief and completed state
    U->>A: Fetch status or result
    A->>P: Read by meeting ID
    A-->>U: Return stored data
```

If the job stays queued, check `docker compose logs worker` in a second window. A missing or invalid key will show in the worker logs or job status. For the API-connected Streamlit app and search, see [Step 5](STEP_5.md).

## Use an existing PostgreSQL installation

If you already have a database, set `DATABASE_URL` to its PostgreSQL connection string and `GROQ_API_KEY` in the worker terminal. Use the same database URL in both terminals and run these commands from the project folder:

```powershell
py -m pip install -r requirements-backend.txt
py -m backend.db
py -m uvicorn backend.api:app
```

In the second terminal, start the worker with `py -m backend.worker`.
