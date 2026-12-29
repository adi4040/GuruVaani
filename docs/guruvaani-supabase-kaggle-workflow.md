# Guruvaani Audio Ingestion: Supabase → Kaggle → Supabase

**Purpose:** Record the implemented audio-ingestion workflow, the Supabase objects it depends on, the Kaggle worker behaviour, and the operational fixes made while bringing the pipeline up.

**Scope:** Original audio is uploaded to Supabase Storage; PostgreSQL creates and leases an ingestion job; Kaggle downloads and transcribes the audio; timestamped JSON/SRT and resumable checkpoints are written back to Supabase Storage; PostgreSQL marks the job complete. The downstream indexing/RAG stage is described only at its integration boundary because it is separate from the ASR worker.

> **Execution model:** The worker is currently run from a Kaggle notebook. GitHub Actions / unattended Kaggle orchestration is a future automation layer, not part of the worker implementation described here.

---

## 1. Architecture at a glance

**Why:** Keep large audio files and transcripts out of PostgreSQL, use Kaggle only for GPU inference, and use Supabase as the durable source of truth for files and job state.

```mermaid
flowchart TD
    A[Admin uploads audio] --> B[Supabase Storage: guruvaani-audio]
    A --> C[FastAPI creates audio_assets row]
    C --> D[FastAPI creates ingestion_jobs row: PENDING]
    D --> E[Kaggle worker claims job through PostgreSQL RPC]
    E --> F[Download original audio from Supabase Storage]
    F --> G[FFmpeg: mono, 16 kHz]
    G --> H[Silero VAD + AI4Bharat IndicConformer]
    H --> I[Timestamped segments]
    I --> J[Upload partial checkpoints to transcripts bucket]
    I --> K[Upload transcript.json and transcript.srt]
    K --> L[worker_finalize_job RPC]
    L --> M[ingestion_jobs: TRANSCRIBED]
    M --> N[Trigger: audio_assets: Ingested]
    K --> O[Downstream indexing / RAG pipeline]
```

### Responsibilities

| Component | Responsibility |
|---|---|
| FastAPI / upload backend | Validate upload, store original audio, create `audio_assets` and `ingestion_jobs` records. |
| Supabase Storage | Store original audio and generated transcript/checkpoint files. |
| Supabase PostgreSQL | Track assets, jobs, leases, attempts, checkpoints, output paths and status. |
| `guruvaani_worker` PostgreSQL role | Let the Kaggle process connect to PostgreSQL and execute only the worker RPCs it needs. |
| Supabase Auth worker user | Authenticate the Kaggle process for private Storage access under Storage RLS. |
| Kaggle notebook | Download, preprocess and transcribe audio; upload outputs; finalize jobs. |
| Downstream indexer | Read finalized transcripts, chunk/embed them and persist searchable document records. This runs separately from the ASR worker. |

## 2. Supabase resources and schema

### 2.1 Storage buckets

**Why:** Original audio and generated artifacts have different lifecycles and access patterns, so they are stored in separate private buckets.

| Bucket | Visibility | Purpose |
|---|---|---|
| `guruvaani-audio` | Private | Original uploaded audio. |
| `transcripts` | Private | Partial checkpoints, final timestamped JSON and SRT files. |

The `transcripts` bucket was created when the worker first returned `NoSuchBucket` during checkpoint upload. The bucket can be checked with:

```sql
SELECT id, name, public
FROM storage.buckets
WHERE id IN ('guruvaani-audio', 'transcripts');
```

If `transcripts` is missing, create it with:

```sql
INSERT INTO storage.buckets (id, name, public)
VALUES ('transcripts', 'transcripts', false)
ON CONFLICT (id) DO NOTHING;
```

### 2.2 Storage object-key convention

**Why:** Supabase Storage APIs take the bucket name and the object key as separate arguments. Repeating the bucket name inside the key makes the worker request a path that does not exist.

- Bucket: `guruvaani-audio`
- Object key: `audio/2026/12/<uuid>.mpeg`
- Correct `audio_assets` values: `bucket_name = 'guruvaani-audio'`, `object_key = 'audio/2026/12/<uuid>.mpeg'`.
- Correct `ingestion_jobs` values: `bucket_name = 'guruvaani-audio'`, `storage_path = 'audio/2026/12/<uuid>.mpeg'`.

**Do not** store `guruvaani-audio/audio/...` in `storage_path`. The worker passes the bucket and relative key separately to the Storage API.

Object keys use ASCII UUID-based names rather than the original Hindi/Marathi filename. The original filename is kept as metadata (`original_filename` / `file_name`). This avoids Storage `InvalidKey` errors caused by non-ASCII key names and keeps object paths predictable.

### 2.3 `public.audio_assets`

**Why:** This table represents the uploaded source asset independently of the worker's processing attempt. It also provides a stable asset identity for the later indexing stage.

The asset fields visible in the project include:

| Column | Purpose |
|---|---|
| `id` | Asset UUID. |
| `bucket_name` | Supabase Storage bucket containing the original. |
| `object_key` | Path relative to the bucket. |
| `original_filename` | User-provided filename for display and metadata. |
| `content_type` | Uploaded MIME type. |
| `expected_size_bytes` | Size declared/expected at upload time. |
| `actual_size_bytes` | Actual stored file size, when measured. |
| `checksum` | File checksum, when calculated. |
| `status` | Asset lifecycle state. |

The status constraint was widened to support upload, transcription and indexing lifecycle states, while remaining case-insensitive:

```sql
ALTER TABLE public.audio_assets
DROP CONSTRAINT IF EXISTS audio_assets_status_check;

ALTER TABLE public.audio_assets
ADD CONSTRAINT audio_assets_status_check
CHECK (
    LOWER(status) IN (
        'uploading',
        'uploaded',
        'ingested',
        'indexing',
        'indexed',
        'failed'
    )
);

ALTER TABLE public.audio_assets
ALTER COLUMN status SET DEFAULT 'Uploaded';
```

The case-insensitive check allows both `uploaded` and `Uploaded`, but the application should write consistent title-case values (`Uploaded`, `Ingested`, etc.) to avoid mixed display values.

### 2.4 `public.ingestion_jobs`

**Why:** A job row decouples the web upload request from long-running GPU work. The API can return immediately while a worker claims and processes the job later.

The worker expects these columns (some existed in the original table; the worker migration added the additional metadata and lease/output fields):

| Column | Purpose |
|---|---|
| `id` | Job UUID. |
| `file_name` | Original/display filename. |
| `storage_path` | Original audio object key relative to `bucket_name`. |
| `status` | Job state (`PENDING`, `DOWNLOADING`, `TRANSCRIBING`, `FAILED`, `TRANSCRIBED`). |
| `error_message` | Last recorded processing error. |
| `created_at`, `updated_at` | Job timestamps. |
| `worker_id` | ID of the Kaggle worker execution that claimed the job. |
| `lease_token` | Ownership token used by heartbeat/status/finalize RPCs. |
| `claimed_at` | Claim timestamp. |
| `lease_expires_at` | Lease expiry timestamp. |
| `attempt_count` | Number of processing attempts. |
| `bucket_name` | Bucket containing the source audio; defaults to `guruvaani-audio`. |
| `language` | ASR language (`hi` or `mr`). |
| `checkpoint_path` | Latest durable partial transcript key in `transcripts`. |
| `transcript_path`, `srt_path` | Final output object keys in `transcripts`. |
| `transcript_bytes`, `srt_bytes` | Uploaded output sizes. |
| `completed_at` | Completion timestamp. |

The additional columns were added with the following migration pattern:

```sql
ALTER TABLE public.ingestion_jobs
ADD COLUMN IF NOT EXISTS bucket_name TEXT NOT NULL DEFAULT 'guruvaani-audio',
ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'hi',
ADD COLUMN IF NOT EXISTS checkpoint_path TEXT,
ADD COLUMN IF NOT EXISTS transcript_path TEXT,
ADD COLUMN IF NOT EXISTS srt_path TEXT,
ADD COLUMN IF NOT EXISTS transcript_bytes BIGINT,
ADD COLUMN IF NOT EXISTS srt_bytes BIGINT,
ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;
```

FastAPI inserts the job with `status = 'PENDING'` after the original audio is successfully stored. `bucket_name` and `storage_path` must point to the same object as `audio_assets.bucket_name` and `audio_assets.object_key`.

### 2.5 Link between `audio_assets` and `ingestion_jobs`

**Why:** `audio_assets` tracks the logical uploaded asset; `ingestion_jobs` tracks an attempt to process it. They are separate records.

In the current worker contract, the matching key is:

```sql
ON audio_assets.bucket_name = ingestion_jobs.bucket_name
AND audio_assets.object_key = ingestion_jobs.storage_path
```

The asset UUID and job UUID are not assumed to be the same. A later indexing schema can use `audio_assets.id` as the stable foreign-key reference.

### 2.6 Worker PostgreSQL role and connection

**Why:** The worker needs database access without using the Supabase service-role key or the application's broader database credentials.

A dedicated PostgreSQL role, `guruvaani_worker`, was created and used by the Kaggle worker. With the Supabase session pooler, the username includes the project reference:

```text
postgresql://guruvaani_worker.<project-ref>:<password>@<session-pooler-host>:5432/postgres?sslmode=require
```

The worker connects with `psycopg` using `DATABASE_URL`. Each database operation opens a short-lived connection, uses `dict_row`, and disables prepared statements for pooler compatibility (`prepare_threshold=None`).

The worker role is granted execution on the worker RPC functions rather than direct unrestricted table access. The functions are `SECURITY DEFINER`, use a constrained `search_path`, and have execution revoked from `PUBLIC` before granting execution to the worker role. The function owner is a privileged database owner.

### 2.7 Supabase Auth worker user and Storage RLS

**Why:** PostgreSQL permissions and Supabase Storage permissions are separate. The database role does not automatically authenticate the worker to private Storage buckets.

A dedicated user was created under **Supabase Dashboard → Authentication → Users**. Kaggle signs in with that user's email/password to obtain a short-lived Storage access token. This Auth user is distinct from the PostgreSQL role `guruvaani_worker`.

The worker uses the Supabase publishable/anon key plus the worker user's Auth credentials. It explicitly rejects `sb_secret_` and `service_role` keys. Storage RLS policies are scoped to the worker Auth UUID and the required bucket:

- `SELECT` on `guruvaani-audio` for the worker, so it can download source audio.
- `INSERT` on `transcripts` for the worker, so it can create checkpoints and final artifacts.
- `SELECT` on `transcripts` for the worker, so it can download checkpoints and verify uploaded files.

The transcript upload policy is important: a successful Auth sign-in alone does not grant permission to insert objects. The observed `403 new row violates row-level security policy` was resolved by adding the worker-specific `INSERT` policy.

Policy pattern (replace `<WORKER_AUTH_UUID>` with the UUID from `auth.users`):

```sql
CREATE POLICY "guruvaani_worker_read_audio"
ON storage.objects
FOR SELECT TO authenticated
USING (
    bucket_id = 'guruvaani-audio'
    AND auth.uid() = '<WORKER_AUTH_UUID>'::uuid
);

CREATE POLICY "guruvaani_worker_upload_transcripts"
ON storage.objects
FOR INSERT TO authenticated
WITH CHECK (
    bucket_id = 'transcripts'
    AND auth.uid() = '<WORKER_AUTH_UUID>'::uuid
);

CREATE POLICY "guruvaani_worker_read_transcripts"
ON storage.objects
FOR SELECT TO authenticated
USING (
    bucket_id = 'transcripts'
    AND auth.uid() = '<WORKER_AUTH_UUID>'::uuid
);
```

Check the Auth UUID using:

```sql
SELECT id, email
FROM auth.users
WHERE email = '<WORKER_EMAIL>';
```

Inspect configured policies using:

```sql
SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'storage'
  AND tablename = 'objects';
```

> These are the effective policy rules used by the worker. If policies already exist under different names, inspect them before creating duplicates.

## 3. Worker RPC functions in PostgreSQL

**Why:** The worker should not implement job locking, lease validation and checkpoint ownership itself. PostgreSQL performs those state transitions atomically and validates the lease token on every mutation.

The following functions were created/used in `public` and checked by the notebook before claiming any job:

| RPC | Input contract | Purpose |
|---|---|---|
| `claim_ingestion_job` | `p_worker_id text`, `p_lease_seconds integer`, `p_max_attempts integer` | Atomically claims one eligible job and returns its row. The claim operation uses row locking (`FOR UPDATE SKIP LOCKED`) so two workers do not claim the same job. |
| `heartbeat_ingestion_job` | `p_job_id uuid`, `p_lease_token uuid`, `p_lease_seconds integer` | Extends the lease only if the caller still owns the job. |
| `worker_update_job` | `p_job_id uuid`, `p_lease_token uuid`, `p_status text`, `p_error_message text` | Changes job status or records an error only for the current lease owner. |
| `worker_get_checkpoint` | `p_job_id uuid`, `p_lease_token uuid` | Returns the latest checkpoint object key for the current job/lease. |
| `worker_save_checkpoint` | `p_checkpoint_path text`, `p_job_id uuid`, `p_lease_token uuid` | Persists the latest checkpoint pointer after its object is uploaded. |
| `worker_finalize_job` | `p_attempt integer`, `p_job_id uuid`, `p_lease_token uuid`, `p_srt_bytes bigint`, `p_srt_path text`, `p_transcript_bytes bigint`, `p_transcript_path text` | Verifies lease ownership and records final output paths/sizes and completion state. Returns a boolean. |

The notebook's `check_contract()` queries PostgreSQL system catalogs to confirm the connected role, `ingestion_jobs` columns, RPC argument names and execute permissions before a job is claimed. A failed preflight must stop before consuming an attempt.

**Finalization type requirement:** The live function signature reported by PostgreSQL uses `p_attempt INTEGER`. The JSONB variant in an earlier notebook snapshot caused an `UndefinedFunction` error. The worker's final implementation must pass an integer for `p_attempt`, not a JSON/JSONB attempt metadata object.

## 4. Kaggle notebook configuration

### 4.1 Runtime and secrets

**Why:** The ASR dependencies are pinned and isolated from Kaggle's base Python so package changes do not unpredictably alter the notebook environment.

Notebook settings:

- Accelerator: GPU (T4 x2 configuration used for testing).
- Internet: enabled, for Hugging Face model download and Supabase access.
- Execution mode: `MODE = "worker"` for database-driven jobs; `MODE = "manual"` for dataset-based transcription tests.
- `MAX_JOBS = 1` in the tested worker configuration.
- `TRANSCRIPT_BUCKET = "transcripts"`.

Kaggle Secrets used in worker mode:

| Secret | Used for |
|---|---|
| `HF_TOKEN` | Hugging Face model access. |
| `DATABASE_URL` | PostgreSQL session-pooler connection as `guruvaani_worker`. |
| `SUPABASE_URL` | Supabase project URL. |
| `SUPABASE_KEY` | Publishable/anon API key, not service-role/secret key. |
| `WORKER_EMAIL` | Dedicated Supabase Auth worker user. |
| `WORKER_PASSWORD` | Password for that Auth worker user. |

Secrets are loaded at runtime with `UserSecretsClient`; they are not hardcoded or printed. Error output is scrubbed to avoid logging secret values.

### 4.2 Isolated Python environment

**Why:** `torch`, `torchaudio`, ONNX Runtime GPU and Transformers need compatible versions. A locked environment makes the Kaggle run repeatable.

The notebook creates a Python 3.12 environment at `/tmp/asr/env` using `uv`, then installs the pinned `requirements.lock`. The main ASR script and worker run using that environment's Python interpreter.

Important pinned packages in the supplied notebook snapshot include:

- `torch==2.6.0`, `torchaudio==2.6.0`
- `transformers==4.57.6`
- `onnx==1.20.1`, `onnxruntime-gpu==1.22.0`
- `silero-vad==6.3`
- `psycopg==3.3.11` / `psycopg-binary==3.3.11`
- `requests`, `soundfile`, `jiwer`, `sentence-transformers`

The notebook checks dependency consistency with `uv pip check`.

### 4.3 Preflight

**Why:** Model/GPU failures should be detected before the worker claims a database job and starts its lease clock.

The preflight checks:

1. CUDA is available.
2. A small CUDA operation can run.
3. ONNX Runtime can initialize and reports its active execution provider.
4. IndicConformer model files can be downloaded/loaded.
5. A small dummy inference runs successfully.

The notebook prints `CHECK PASSED` when the model check succeeds. The worker also validates the GPU and loads ASR/VAD models before claiming a job so model startup time does not consume the job lease.

## 5. End-to-end worker execution

### Step 1 — Validate database and Storage contracts

**Why:** Catch missing columns, incorrect RPC signatures, wrong PostgreSQL role and authentication problems before claiming work.

The worker:

1. Connects to PostgreSQL as `guruvaani_worker`.
2. Reads the actual `public.ingestion_jobs` columns from PostgreSQL catalogs.
3. Checks all six required RPC names, their parameter names and execute privileges.
4. Confirms the claim result contains the fields required for processing (`id`, `lease_token`, `bucket_name`, `language`, `attempt_count`, and `object_key` or `storage_path`).
5. Signs in to Supabase Auth and confirms Storage authentication.

Expected log markers include:

```text
Database contract OK
Storage sign-in OK
```

### Step 2 — Load model and claim a job

**Why:** Load large model assets before claiming so a slow model download does not waste the lease duration.

The worker creates a unique `WORKER_ID` (UUID) for each Kaggle execution, loads IndicConformer and Silero VAD, then calls:

```sql
SELECT *
FROM public.claim_ingestion_job(
    p_worker_id      => '<WORKER_ID>',
    p_lease_seconds  => 1800,
    p_max_attempts   => 3
);
```

The claim RPC returns one eligible row or no row. The row includes the job UUID, bucket/object path, language, attempt count and lease token. The worker does not use the job UUID as the Storage object key; it uses the bucket and relative object key from the job row.

Worker settings in the notebook:

- Lease duration: 1,800 seconds (30 minutes).
- Heartbeat interval: 300 seconds (5 minutes).
- Maximum attempts: 3.
- Maximum jobs per notebook execution: controlled by `MAX_JOBS` (set to 1 in the tested configuration).

### Step 3 — Maintain lease ownership

**Why:** Transcription can take many minutes. A lease prevents an old or stalled worker from writing results after another worker has reclaimed the job.

A background heartbeat thread calls `heartbeat_ingestion_job` every five minutes. Every state-changing RPC also passes both `job_id` and `lease_token`.

The worker updates status as it progresses:

```text
PENDING → DOWNLOADING → TRANSCRIBING → TRANSCRIBED
                                  ↘ FAILED
```

If the heartbeat or lease check indicates that ownership is lost or expired, the worker stops processing and does not write more job state. If a job fails before finalization, it calls `worker_update_job(..., 'FAILED', error_message)`. If finalization itself has an uncertain result, the worker does not overwrite the row with `FAILED`; it checks the database because the finalize transaction may already have committed. Expired jobs become eligible for retry subject to `p_max_attempts`.

### Step 4 — Download original audio

**Why:** The audio file is stored durably in Supabase; Kaggle only needs a temporary local copy for inference.

The worker obtains:

```text
bucket = job.bucket_name
key    = job.object_key OR job.storage_path
```

It validates that the bucket/key exist, maps language aliases to `hi` or `mr`, validates the audio extension, then downloads through the authenticated Supabase Storage endpoint.

Local path pattern:

```text
/kaggle/working/audio/<job-uuid>.<original-extension>
```

The download streams to a `.part` file, checks the downloaded size against `Content-Length`, then atomically renames the file. Failed requests are retried with backoff. The bucket prefix must not appear inside `key`.

### Step 5 — Preprocess audio and transcribe

**Why:** IndicConformer expects normalized audio input, and VAD avoids running ASR on long silent spans.

The worker uses:

- ASR model: `ai4bharat/indic-conformer-600m-multilingual`.
- Supported languages: Hindi (`hi`) and Marathi (`mr`).
- Audio conversion: FFmpeg to mono, 16,000 Hz, PCM WAV.
- VAD: Silero VAD.
- Decoder: RNNT.

VAD configuration in the supplied notebook:

| Setting | Value |
|---|---:|
| Speech threshold | `0.4` |
| Maximum speech span | `15` seconds |
| Minimum silence | `500` ms |
| Speech padding | `200` ms |
| Merge gap | `0.6` seconds |

The worker transcribes each detected speech span and stores segment-level records containing `start`, `end` and `text`. The final JSON also contains source filename, language, duration, ASR configuration, source size, segments and time-based chunks. The supplied chunk builder targets windows of up to 75 seconds with 15 seconds of overlap. SRT subtitles are generated from the same timestamped segments, so JSON and SRT share the ASR segment timings.

### Step 6 — Write durable checkpoints

**Why:** A 30–40 minute recording should not need to be transcribed from the beginning after a transient worker failure or expired lease.

Every 20 completed speech pieces, the worker:

1. Writes a local partial JSON file.
2. Uploads it as a new object to the private `transcripts` bucket.
3. Calls `worker_save_checkpoint` to store the object key in `ingestion_jobs.checkpoint_path`.

Object-key pattern:

```text
<job-uuid>/attempts/<attempt-uuid>/transcript.partial-00020.json
```

Each attempt has its own directory; checkpoint objects are insert-only and are not overwritten.

When a job is retried, `worker_get_checkpoint` returns the last saved checkpoint key. The worker downloads it and accepts it only if the saved identity matches:

- SHA-256 of the original audio;
- normalized language;
- VAD/decoder configuration;
- ASR model name;
- Hugging Face model revision.

The longest valid checkpoint is resumed. A checkpoint-upload warning is logged and does not immediately fail transcription; final transcript and SRT uploads are still required for successful finalization.

### Step 7 — Upload final transcript and SRT

**Why:** Final outputs must be durable and independently retrievable without depending on Kaggle's temporary filesystem.

The worker uploads:

```text
<job-uuid>/attempts/<attempt-uuid>/transcript.json
<job-uuid>/attempts/<attempt-uuid>/transcript.srt
```

The JSON is uploaded with `application/json`; SRT is uploaded with `text/plain; charset=utf-8`.

The Storage helper uses insert-only uploads (`x-upsert: false`). If an object already exists, it downloads the existing object and compares SHA-256 against the local file. Every successful upload is also downloaded and hash-verified. This prevents a retry from silently accepting an incomplete or different object.

### Step 8 — Finalize the job in PostgreSQL

**Why:** PostgreSQL is the authoritative record of completion. A local file or a successful Storage upload alone does not mean the ingestion job is complete.

After both final files are uploaded and verified, the worker calls `worker_finalize_job` with the job ID, lease token, final paths, byte sizes and integer attempt number. The function rechecks lease ownership and records the output metadata/completion state. On success, the job becomes:

```text
status = 'TRANSCRIBED'
transcript_path = '<job-uuid>/attempts/<attempt-uuid>/transcript.json'
srt_path        = '<job-uuid>/attempts/<attempt-uuid>/transcript.srt'
transcript_bytes = <uploaded JSON size>
srt_bytes        = <uploaded SRT size>
completed_at     = <completion timestamp>
```

The worker logs `TRANSCRIBED: <transcript-path>` only after the finalize RPC returns success.

### Step 9 — Propagate status to `audio_assets`

**Why:** The job table records processing execution; the asset table should reflect the user-visible lifecycle of the uploaded audio.

The intended database rule is: when an `ingestion_jobs` row transitions to `TRANSCRIBED`, update its matching `audio_assets` row to `Ingested`, matching on `bucket_name` and object key.

Trigger function/trigger used for this rule:

```sql
CREATE OR REPLACE FUNCTION public.mark_audio_asset_ingested()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.status = 'TRANSCRIBED'
       AND OLD.status IS DISTINCT FROM NEW.status THEN
        UPDATE public.audio_assets
        SET status = 'Ingested'
        WHERE bucket_name = NEW.bucket_name
          AND object_key = NEW.storage_path;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Audio asset not found for ingestion job %', NEW.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_mark_audio_asset_ingested
ON public.ingestion_jobs;

CREATE TRIGGER trg_mark_audio_asset_ingested
AFTER UPDATE OF status ON public.ingestion_jobs
FOR EACH ROW
WHEN (
    NEW.status = 'TRANSCRIBED'
    AND OLD.status IS DISTINCT FROM NEW.status
)
EXECUTE FUNCTION public.mark_audio_asset_ingested();
```

**Deployment verification:** The SQL above is the status-sync implementation prepared during this work. Confirm the trigger exists in the live database before relying on automatic asset status propagation:

```sql
SELECT tgname
FROM pg_trigger
WHERE tgrelid = 'public.ingestion_jobs'::regclass
  AND NOT tgisinternal
  AND tgname = 'trg_mark_audio_asset_ingested';
```

If no row is returned, apply the trigger SQL. The trigger function must be owned by a database role that can update `public.audio_assets`.

## 6. Downstream indexing and RAG boundary

**Why:** ASR and indexing have different failure modes and resource requirements. A Gemini rate limit or embedding/indexing error should not force the original audio to be transcribed again.

The Kaggle worker's responsibility ends after the timestamped JSON/SRT artifacts are uploaded and the ingestion job is finalized. Indexing is a separate downstream process that reads the final transcript JSON from the `transcripts` bucket.

The indexing schema discussed for `public.guruvaani_documents` includes:

- `asset_id`: associates each indexed document/chunk with `audio_assets.id`;
- `chunk_index`: preserves the chunk's order within the source asset.

The current indexing work is downstream of this notebook. Do not put embedding generation inside the Kaggle ASR worker unless the architecture is deliberately changed. The worker's JSON `segments` and generated `chunks` preserve transcript text and time boundaries for the indexer. The indexer should preserve source asset identity, language, start/end timestamps and chunk ordering in its stored metadata.

> The exact live column types, foreign-key actions, vector dimensions, embedding model settings and indexing RPCs should be taken from the indexing migrations/source code. They are not inferred in this document from the ASR notebook.

## 7. Failure handling and fixes recorded during implementation

| Symptom | Cause | Resolution / rule |
|---|---|---|
| `NoSuchKey` while downloading source audio | Bucket name was duplicated in `storage_path`. | Keep bucket in `bucket_name`; store only the relative object key in `storage_path`. |
| `InvalidKey` for uploaded audio | Original filename contained non-ASCII characters. | Use an ASCII UUID-based object key; retain the original name as metadata. |
| `NoSuchBucket` while writing checkpoints | `transcripts` bucket did not exist. | Create the private `transcripts` bucket. |
| `403 new row violates row-level security policy` on transcript upload | Worker Auth user lacked `INSERT` on `storage.objects` for `transcripts`. | Add a worker-UUID-scoped `INSERT` policy; also provide `SELECT` for checkpoint download and upload verification. |
| `NoSuchKey` despite a matching asset row | Job path did not exactly match the actual Storage object key. | Compare `ingestion_jobs.storage_path` with `storage.objects.name`; they must match character-for-character. |
| `UndefinedFunction` calling `worker_finalize_job` | Worker passed `p_attempt` as JSONB while PostgreSQL exposed `p_attempt integer`. | Pass an integer and explicitly cast numeric byte counts to `BIGINT` in the SQL call. |
| Lease expires during a long run | Worker did not renew ownership. | Background heartbeat every 300 seconds against a 1,800-second lease. |
| A failed run would repeat already-completed speech spans | Only local partial results existed or checkpoint pointer was not saved. | Persist each 20-piece checkpoint to Storage and save its key through the lease-protected RPC. |

### Useful diagnostic SQL

Check a job and its output paths:

```sql
SELECT
    id, status, bucket_name, storage_path, checkpoint_path,
    transcript_path, srt_path, attempt_count, error_message,
    lease_expires_at, completed_at
FROM public.ingestion_jobs
WHERE id = '<JOB_UUID>';
```

Find the real object key in Storage by a filename/UUID fragment:

```sql
SELECT bucket_id, name, created_at, metadata
FROM storage.objects
WHERE bucket_id = 'guruvaani-audio'
  AND name ILIKE '%<UUID_FRAGMENT>%';
```

Inspect the asset/job join:

```sql
SELECT
    j.id AS job_id,
    j.status AS job_status,
    j.bucket_name,
    j.storage_path,
    a.id AS asset_id,
    a.status AS asset_status
FROM public.ingestion_jobs AS j
LEFT JOIN public.audio_assets AS a
  ON a.bucket_name = j.bucket_name
 AND a.object_key = j.storage_path;
```

## 8. Operational runbook

**Why:** A predictable run sequence reduces wasted GPU time and prevents jobs being claimed before the environment or database is ready.

1. Confirm original audio exists in `guruvaani-audio` and the `audio_assets` row has the correct `bucket_name` and relative `object_key`.
2. Confirm a matching `ingestion_jobs` row exists with `status = 'PENDING'`, correct `bucket_name`, `storage_path` and `language` (`hi` or `mr`).
3. In Kaggle, enable GPU and Internet; ensure all six Kaggle Secrets are attached.
4. Set `MODE = "worker"` and `MAX_JOBS` to the intended number of jobs for the run.
5. Run the notebook from the top so the locked environment, secrets and generated scripts are recreated.
6. Run the worker preflight (`worker("check")`). It should report `Database contract OK` and `Storage sign-in OK`.
7. Run the worker (`worker("run", "--max-jobs", ... )`).
8. Confirm `TRANSCRIBED` in `ingestion_jobs`, verify transcript/SRT objects in `transcripts`, and confirm the matching asset is `Ingested` if the trigger is installed.
9. Stop the interactive Kaggle session manually after the run if no more work is queued. The Python worker exiting does not itself guarantee the interactive Kaggle session has stopped.

## 9. Automation boundary and repository follow-up

**Why:** Keep GPU processing code independent from scheduling and session orchestration.

The notebook currently supports database-driven worker mode, but the supplied notebook does not contain a completed GitHub Actions workflow. Future automation can use GitHub Actions to trigger a Kaggle batch execution, monitor its result and verify the PostgreSQL job status. This is separate from the ASR worker's `process_job()` logic.

The notebook creates `/kaggle/working/asr_pipeline.py` and `/kaggle/working/worker.py` at runtime through `%%writefile` cells. Those files do not automatically become repository files when the notebook runs. The code currently lives in notebook cells unless separately exported and committed.

To make the implementation traceable in the repository, check in:

- this document under `docs/`;
- the Kaggle notebook export or, preferably, the generated `worker.py`, `asr_pipeline.py` and pinned `requirements.lock`;
- the exact Supabase SQL migrations/RPC definitions used in production;
- an environment-variable template containing names only, never actual credentials.

### Snapshot alignment note

The supplied `guruvaani_worker.ipynb` snapshot has a `finalize_job()` implementation that serializes the `attempt` object as JSONB. The live PostgreSQL function signature observed during debugging expects `p_attempt INTEGER`. The currently working notebook/script should therefore be the corrected copy that passes an integer. Before committing the notebook, verify that the JSONB call has been removed; otherwise the repository copy will reintroduce the previously observed finalization error.

---

## 10. Completion criteria

An audio asset is fully ingested when all of the following are true:

- The original audio object exists in `guruvaani-audio`.
- `audio_assets` contains the source metadata and has status `Ingested`.
- The corresponding `ingestion_jobs` row is `TRANSCRIBED`.
- `transcript_path` and `srt_path` point to existing objects in `transcripts`.
- The transcript JSON contains the source language and timestamped segments.
- The transcript/SRT byte counts and completion timestamp are recorded in PostgreSQL.
- The downstream indexer can resolve the transcript back to `audio_assets.id` and preserve chunk order and timestamps.

**Source of truth:** Supabase PostgreSQL records job/asset state and object references; Supabase Storage contains the original audio and generated files; Kaggle's local filesystem is temporary processing space only.
