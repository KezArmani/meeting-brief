CREATE TABLE IF NOT EXISTS meetings (
    id uuid PRIMARY KEY,
    source_type text NOT NULL CHECK (source_type IN ('transcript', 'media')),
    source_filename text,
    title text NOT NULL DEFAULT '',
    transcript text,
    summary text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (source_type = 'transcript' AND transcript IS NOT NULL AND source_filename IS NULL)
        OR (source_type = 'media' AND source_filename IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS meeting_jobs (
    meeting_id uuid PRIMARY KEY REFERENCES meetings(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'completed', 'failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    queued_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_until timestamptz,
    error_message text,
    CHECK (
        (status = 'processing' AND lease_token IS NOT NULL AND lease_until IS NOT NULL)
        OR (status <> 'processing' AND lease_token IS NULL AND lease_until IS NULL)
    ),
    CHECK ((status = 'failed') = (error_message IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS meeting_jobs_queue_idx
    ON meeting_jobs (queued_at, meeting_id) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS meeting_jobs_lease_idx
    ON meeting_jobs (lease_until) WHERE status = 'processing';

CREATE TABLE IF NOT EXISTS meeting_media (
    meeting_id uuid PRIMARY KEY REFERENCES meetings(id) ON DELETE CASCADE,
    content bytea NOT NULL CHECK (
        octet_length(content) BETWEEN 1 AND 209715200
    )
);

CREATE TABLE IF NOT EXISTS meeting_decisions (
    meeting_id uuid NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    description text NOT NULL,
    PRIMARY KEY (meeting_id, position)
);

CREATE TABLE IF NOT EXISTS meeting_action_items (
    meeting_id uuid NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    task text NOT NULL,
    owner text,
    due text,
    PRIMARY KEY (meeting_id, position)
);

ALTER TABLE meetings ADD COLUMN IF NOT EXISTS search_document tsvector;

CREATE OR REPLACE FUNCTION build_meeting_search_document(target_id uuid)
RETURNS tsvector
LANGUAGE sql STABLE
AS $$
    SELECT
        setweight(to_tsvector('english', m.title), 'A')
        || setweight(to_tsvector('english', coalesce(m.summary, '')), 'B')
        || setweight(to_tsvector('english', coalesce((
            SELECT string_agg(d.description, ' ' ORDER BY d.position)
            FROM meeting_decisions d WHERE d.meeting_id = m.id
        ), '')), 'B')
        || setweight(to_tsvector('english', coalesce((
            SELECT string_agg(concat_ws(' ', a.task, a.owner, a.due), ' ' ORDER BY a.position)
            FROM meeting_action_items a WHERE a.meeting_id = m.id
        ), '')), 'B')
        || setweight(to_tsvector('english', coalesce(m.transcript, '')), 'D')
    FROM meetings m WHERE m.id = target_id;
$$;

UPDATE meetings AS m
SET search_document = build_meeting_search_document(m.id)
FROM meeting_jobs AS j
WHERE j.meeting_id = m.id AND j.status = 'completed' AND m.search_document IS NULL;

CREATE INDEX IF NOT EXISTS meetings_search_idx ON meetings USING gin (search_document);
