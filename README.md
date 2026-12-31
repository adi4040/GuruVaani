# GuruVaani

GuruVaani is an audio retrieval and question-answering system for spiritual discourses. It accepts uploaded audio, transcribes it on GPU with timestamped segments, indexes the transcript into a PostgreSQL vector store, and answers user questions with grounded summaries and source citations (file, language, and start/end timestamps).

The project is organized around four stages:

1. **Upload** — FastAPI backend creates asset/job records and issues Supabase S3 pre-signed URLs for direct or multipart upload.
2. **Transcription** — a Kaggle notebook worker claims jobs from PostgreSQL, runs Silero VAD + AI4Bharat IndicConformer, and writes timestamped JSON/SRT artifacts back to Supabase Storage.
3. **Indexing** — the backend downloads the final transcript JSON, embeds its time-based chunks with Gemini, and stores vectors in PostgreSQL (`pgvector` via `langchain-postgres`).
4. **RAG** — the backend retrieves the top matching chunks and asks Gemini for up to three grounded summaries with citation metadata, rendered in a Next.js + shadcn/ui web app styled with Tailwind CSS v4.

---

## Architecture

```text
Next.js Web UI (apps/web + packages/ui)
        |
        | HTTP (NEXT_PUBLIC_API_BASE_URL)
        v
FastAPI backend (apps/api/app/)
  |-- /api/v1/uploads/*        pre-signed S3 upload, verification, asset status, indexing trigger
  |-- /api/v1/ingestion-jobs/* ingestion job inspection
  |-- /api/v1/rag/query        retrieval + structured Gemini generation
  |-- /health
        |
        +--> PostgreSQL (Supabase)
        |      audio_assets
        |      ingestion_jobs
        |      guruvaani_documents (pgvector)
        |
        +--> Supabase Storage (S3 protocol)
        |      guruvaani-audio   original uploaded audio
        |      transcripts       checkpoints, transcript.json, transcript.srt
        |
        +--> Gemini API
               embeddings + chat model

Kaggle notebook worker (kaggle_worker/final-guruvaani.ipynb)
        |
        +--> PostgreSQL RPCs (claim / heartbeat / update / checkpoint / finalize)
        +--> Supabase Storage REST API (Auth user + RLS)
        +--> Silero VAD + AI4Bharat IndicConformer (GPU)
```

### Ingestion lifecycle

```text
upload initiated        audio_assets.status = uploading
upload completed        audio_assets.status = uploaded
                        ingestion_jobs.status = PENDING
worker claims job       DOWNLOADING -> TRANSCRIBING -> TRANSCRIBED
worker failure          FAILED (retried up to 3 attempts while lease expires)
transcript finalized    audio_assets.status = Ingested (via DB trigger, when installed)
manual indexing         audio_assets.status = INDEXING -> INDEXED / FAILED
```

The ingestion job table is treated as an immutable ingestion record by the backend. Indexing reads it only to locate the transcript output.

---

## Repository Layout

```text
.
├── app/
│   ├── main.py                     FastAPI app entry point
│   ├── api/routes/
│   │   ├── upload.py               upload, asset list/get, indexing trigger
│   │   ├── jobs.py                 ingestion job list/get
│   │   ├── rag.py                  RAG query endpoint
│   │   └── health.py               health endpoint
│   ├── core/config.py              environment-backed Settings dataclass
│   ├── db/
│   │   ├── models.py               SQLAlchemy models: AudioAsset, IngestionJob
│   │   └── session.py              engine/session factory, URL normalization
│   ├── schemas/
│   │   ├── upload.py               upload/job request/response models
│   │   └── rag.py                  RAG request/response models
│   └── services/
│       ├── storage.py              upload workflow + DB state transitions
│       ├── s3_storage.py           boto3 wrapper for Supabase S3
│       ├── indexing.py             transcript parsing, embedding, vector storage
│       └── rag.py                  retrieval + Gemini structured output chain
├── frontend/
│   └── app.py                      Streamlit UI (Upload, Documents, Ask GuruVaani)
├── kaggle_worker/
│   ├── final-guruvaani.ipynb       Kaggle worker + ASR pipeline (notebook cells)
│   └── kernel-metadata.json        Kaggle kernel metadata
├── sql/
│   ├── 001_create_audio_assets.sql
│   ├── 002_create_ingestion_jobs.sql
│   ├── 003_add_bucket_and_language_to_ingestion_jobs.sql
│   ├── 004_add_vector_metadata.sql
│   └── 005_update_audio_assets_status_check.sql
├── docs/
│   ├── guruvaani-supabase-kaggle-workflow.md
│   └── indexing-and-rag.md
├── experiments/
│   ├── indexing.py                 original standalone indexing experiment
│   ├── rag.py                      original standalone RAG experiment
│   └── transcripts.py              transcript helper experiment
├── tests/
│   ├── test_uploads.py
│   ├── test_indexing.py
│   └── test_rag.py
├── transcripts/                    sample transcript JSON/SRT fixtures
├── uploads/                        local test upload artifacts (git-ignored)
├── .github/workflows/
│   └── kaggle-ingestion.yml        manual/dispatch Kaggle worker trigger
├── requirements.txt
├── .env.example
└── .streamlit/config.toml
```

---

## Prerequisites

- Python 3.12+ (the backend tests run on the repository virtualenv)
- PostgreSQL with the `pgvector` extension, hosted on Supabase (recommended)
- Two private Supabase Storage buckets: `guruvaani-audio` and `transcripts`
- A Supabase S3 access key/secret for the backend
- A dedicated Supabase Auth user with Storage RLS policies for the Kaggle worker
- A Google AI Studio API key for Gemini embeddings and chat
- For transcription: a Kaggle notebook session with GPU and Internet enabled, plus the required Kaggle Secrets

---

## Setup

### 1. Create and activate a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and fill in values:

```dotenv
GOOGLE_API_KEY=your-google-api-key
DATABASE_URL=postgresql://postgres.<project_ref>:password@<pooler-host>:5432/postgres?sslmode=require

SUPABASE_S3_ENDPOINT=https://<project_ref>.storage.supabase.co/storage/v1/s3
SUPABASE_S3_REGION=ap-south-1
SUPABASE_S3_ACCESS_KEY_ID=your-s3-access-key-id
SUPABASE_S3_SECRET_ACCESS_KEY=your-s3-secret-access-key
SUPABASE_S3_BUCKET=guruvaani-audio
TRANSCRIPT_S3_BUCKET=transcripts

APP_NAME=GuruVaani Backend
MAX_UPLOAD_SIZE_MB=1024
MULTIPART_THRESHOLD_MB=25
MULTIPART_PART_SIZE_MB=10
PRESIGNED_URL_EXPIRY_SECONDS=3600

EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIMENSIONS=1536
CHAT_MODEL=gemini-3.5-flash-lite
VECTOR_TABLE_NAME=guruvaani_documents
RAG_TOP_K=3
INDEXING_BATCH_SIZE=50
INDEXING_BATCH_SLEEP_SECONDS=35
```

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini API key for embeddings and RAG chat |
| `DATABASE_URL` | PostgreSQL connection string (psycopg v3 dialect is applied automatically) |
| `SUPABASE_S3_ENDPOINT` | Supabase S3-compatible endpoint |
| `SUPABASE_S3_REGION` | S3 region configured for the Supabase project |
| `SUPABASE_S3_ACCESS_KEY_ID` / `SUPABASE_S3_SECRET_ACCESS_KEY` | Supabase S3 credentials used by boto3 |
| `SUPABASE_S3_BUCKET` | Bucket for original audio (`guruvaani-audio`) |
| `TRANSCRIPT_S3_BUCKET` | Bucket for checkpoints and final transcripts (`transcripts`) |
| `MAX_UPLOAD_SIZE_MB` | Maximum accepted upload size (default 1024 MB) |
| `MULTIPART_THRESHOLD_MB` | Size above which multipart upload is used (default 25 MB) |
| `MULTIPART_PART_SIZE_MB` | Configured multipart part size (minimum 5 MB enforced) |
| `PRESIGNED_URL_EXPIRY_SECONDS` | Lifetime of pre-signed upload URLs |
| `EMBEDDING_MODEL` | Gemini embedding model name |
| `EMBEDDING_DIMENSIONS` | Embedding vector dimension; must match the vector table |
| `CHAT_MODEL` | Gemini chat model for RAG generation |
| `VECTOR_TABLE_NAME` | pgvector table name (default `guruvaani_documents`) |
| `RAG_TOP_K` | Number of chunks retrieved per query |
| `INDEXING_BATCH_SIZE` | Chunks per embedding request batch |
| `INDEXING_BATCH_SLEEP_SECONDS` | Delay between embedding batches (rate-limit control) |

### 3. Apply database migrations

Run the SQL files in `sql/` in order using the Supabase SQL editor or `psql`.

- `001` creates `audio_assets` and its update trigger.
- `002` creates `ingestion_jobs` and its update trigger.
- `003` adds/backfills `bucket_name` and `language` for older job tables.
- `004` adds `asset_id` (UUID FK to `audio_assets` with cascade delete) and `chunk_index` (with check, unique partial index, and lookup index) to `guruvaani_documents`. The base vector table must already exist with the columns expected by `PGVectorStore` (`langchain_id`, `content`, `embedding`, `file`, `language`, `start_sec`, `end_sec`, `langchain_metadata`).
- `005` widens the `audio_assets` status constraint to the case-insensitive set: `pending`, `uploading`, `uploaded`, `ingested`, `processing`, `indexing`, `indexed`, `failed`, `aborted`.

The Kaggle worker also depends on PostgreSQL RPC functions (`claim_ingestion_job`, `heartbeat_ingestion_job`, `worker_update_job`, `worker_get_checkpoint`, `worker_save_checkpoint`, `worker_finalize_job`), lease/output columns on `ingestion_jobs`, a `guruvaani_worker` database role, a status-sync trigger, and Storage RLS policies. The intended definitions and operational details are documented in `docs/guruvaani-supabase-kaggle-workflow.md`.

---

## Running the Backend

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The API is served at `http://127.0.0.1:8000`, with routes under `/api/v1`. On startup, `init_db()` creates ORM tables if they do not already exist; it does not alter existing tables or manage `guruvaani_documents`.

### API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service health check |
| `GET` | `/api/v1/uploads` | List audio assets, newest first. Optional `status` (case-insensitive) and `limit` (1–200, default 50) |
| `POST` | `/api/v1/uploads/initiate` | Validate upload and return direct pre-signed URL or multipart part URLs |
| `POST` | `/api/v1/uploads/{asset_id}/complete` | Complete multipart upload, verify stored size, mark asset `uploaded`, create `PENDING` ingestion job |
| `POST` | `/api/v1/uploads/{asset_id}/abort` | Abort multipart upload and mark asset `aborted` |
| `GET` | `/api/v1/uploads/{asset_id}` | Get a single audio asset |
| `POST` | `/api/v1/uploads/{asset_id}/index` | Download the transcript for an asset, embed its chunks, store vectors, update asset status |
| `GET` | `/api/v1/ingestion-jobs` | List ingestion jobs, newest first. Optional `status` and `limit` |
| `GET` | `/api/v1/ingestion-jobs/{job_id}` | Get a single ingestion job |
| `POST` | `/api/v1/rag/query` | Answer a question with up to three cited source summaries |

#### Upload flow

1. `POST /api/v1/uploads/initiate`

```json
{
  "filename": "discourse.mp3",
  "content_type": "audio/mpeg",
  "expected_size_bytes": 52428800,
  "checksum": "optional-sha256"
}
```

Response:

```json
{
  "asset_id": "uuid",
  "bucket_name": "guruvaani-audio",
  "object_key": "audio/2026/12/<uuid>.mp3",
  "strategy": "multipart",
  "upload_id": "...",
  "part_size_bytes": 10485760,
  "parts": [{"part_number": 1, "presigned_url": "..."}]
}
```

2. Upload the file to the returned URL(s).
3. `POST /api/v1/uploads/{asset_id}/complete` with `upload_id`, uploaded `parts` (ETags), optional `checksum`, and `language` (`hi` or `mr` are supported by the transcription worker).

Allowed upload extensions: `.mp3`, `.wav`, `.m4a`, `.ogg`, `.flac`, `.aac`, `.mpeg`, `.json`, `.txt`.

#### RAG query

`POST /api/v1/rag/query`

```json
{
  "question": "What does Swamiji say about meditation?"
}
```

Response when sources are found:

```json
{
  "answer": null,
  "sources": [
    {
      "doc_id": 2,
      "summary": "Swamiji says .. ...",
      "file": "discourse.mp3",
      "language": "hi",
      "start_sec": 55.2,
      "end_sec": 92.4
    }
  ]
}
```

Response when the retrieved context does not answer the question:

```json
{
  "answer": "IDK",
  "sources": []
}
```

The RAG chain retrieves `RAG_TOP_K` chunks, asks Gemini for at most three distinct relevant chunks with one grounded summary each, then maps the selected chunk IDs back to citation metadata. Unknown, duplicate, blank, or `IDK` summaries are discarded.

---

## Running the Frontend & Monorepo

Install JS/TS workspace dependencies with `pnpm` (never `npm` or `yarn`):

```powershell
pnpm install
```

Run both Next.js (`apps/web` at `http://localhost:3000`) and FastAPI (`apps/api` at `http://127.0.0.1:8000`):

```powershell
pnpm dev
```

Or run them separately:

```powershell
pnpm dev:web
pnpm dev:api
```

Useful workspace scripts:

- `pnpm typecheck` — TypeScript checks across `packages/ui` and `apps/web`
- `pnpm lint` — ESLint across `packages/ui` and `apps/web`
- `pnpm build` — production build of `apps/web`
- `pnpm test:api` — backend `unittest` suite in `apps/api`
- `pnpm ui:add <component>` — add a shadcn/ui primitive into `packages/ui`

The web app (`apps/web`, styled with Tailwind CSS v4 using the **GuruVaani Archival Sanctuary** design tokens in `packages/ui/src/styles/globals.css`) has three pages:

- **Ask GuruVaani (`/`)** — sends a question to `POST /api/v1/rag/query` and renders up to three grounded source cards with summary, language badge (`Hindi · hi` / `Marathi · mr`), filename, and `MM:SS` / `HH:MM:SS` timestamp citation (or a calm empty state when no grounded passage is found).
- **Discourse Library (`/library`)** — joins `GET /api/v1/ingestion-jobs` with `GET /api/v1/uploads` by `(bucket_name, storage_path === object_key)`, renders icon + semantic `state-*` lifecycle badges, and shows **Index for Search** when a job is `TRANSCRIBED` and its asset is neither `INDEXING` nor `INDEXED`.
- **Upload Discourse (`/upload`)** — restricts language selection to `hi` and `mr`, supports optional client-side SHA-256 checksumming, streams direct (`<= 25 MB`) and multipart (`> 25 MB`) uploads with part-by-part progress, and calls `/abort` on cancellation or failure.

Configure the API target via `NEXT_PUBLIC_API_BASE_URL` (defaults to `http://localhost:8000`) and backend allowed origins via `CORS_ORIGINS` (defaults to `http://localhost:3000,http://127.0.0.1:3000`).

---

## Transcription Worker (Kaggle)

The worker is implemented as notebook cells in `kaggle_worker/final-guruvaani.ipynb`.

### Notebook configuration

- `MODE = "worker"` processes PostgreSQL jobs; `MODE = "manual"` transcribes a Kaggle dataset input.
- `MAX_JOBS = 1` controls jobs processed per execution.
- `TRANSCRIPT_BUCKET = "transcripts"`.
- Kaggle secrets required in worker mode: `HF_TOKEN`, `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_KEY` (publishable/anon key, not service-role), `WORKER_EMAIL`, `WORKER_PASSWORD`.
- Kaggle GPU and Internet must be enabled.

### What the worker does

1. Creates an isolated Python 3.12 environment with `uv` and pinned `requirements.lock` (torch 2.6, transformers 4.57.6, onnxruntime-gpu 1.22, silero-vad 6.3, psycopg 3.3.11).
2. Preflights GPU, ONNX Runtime provider, and IndicConformer model loading (`asr_pipeline.py check`).
3. Runs a database contract check (`worker.py check`): verifies the `guruvaani_worker` role, required `ingestion_jobs` columns, RPC signatures/execute permissions, and Supabase Storage sign-in, without claiming a job.
4. Loads models before claiming to avoid consuming lease time.
5. Claims a job via `claim_ingestion_job` with a 1800-second lease and maximum 3 attempts.
6. Downloads the source audio from Supabase Storage (Auth sign-in + RLS), streaming to `.part`, verifying `Content-Length`, then renaming.
7. Transcribes with:
   - Model: `ai4bharat/indic-conformer-600m-multilingual`
   - Languages: `hi`, `mr`
   - Audio normalization: FFmpeg mono, 16 kHz, PCM WAV
   - VAD: Silero VAD (`threshold=0.4`, max speech 15 s, min silence 500 ms, padding 200 ms, merge gap 0.6 s)
   - Decoder: RNNT
8. Builds transcript JSON with `file`, `language`, `duration`, `config`, `size`, `segments` (`start`, `end`, `text`), and `chunks` (windows up to 75 s with 15 s overlap), plus an SRT file.
9. Maintains a lease heartbeat every 300 s and writes insert-only checkpoints every 20 segments to `<job_id>/attempts/<attempt_id>/transcript.partial-NNNNN.json`. Checkpoints are resumed only when audio SHA-256, language, config, model name, and model revision match.
10. Uploads `<job_id>/attempts/<attempt_id>/transcript.json` and `transcript.srt`, verifying each upload by downloading it back and comparing SHA-256.
11. Calls `worker_finalize_job` with the integer attempt number, lease token, paths, and byte sizes; logs `TRANSCRIBED: <path>` only after success.

Failure handling: a lost/expired lease stops processing without further writes. If finalization is uncertain, the job is not overwritten with `FAILED`, because the finalize transaction may have committed.

### Kaggle automation

`.github/workflows/kaggle-ingestion.yml` runs on manual dispatch or a `new_audio_uploaded` repository dispatch event, pushes the notebook with the Kaggle CLI, and polls its status until completion or failure. Note that `kaggle_worker/kernel-metadata.json` currently declares GPU disabled; enable GPU in the metadata or notebook settings before expecting the worker preflight to pass.

---

## Indexing Pipeline

`app/services/indexing.py`:

1. Refuses to run if the asset is already `INDEXED` (returns early) or `INDEXING` (HTTP 409).
2. Acquires the asset with `SELECT ... FOR UPDATE SKIP LOCKED`, rechecks status, sets `INDEXING`, and commits.
3. Finds the matching `ingestion_jobs` row by `(bucket_name, storage_path) == (audio_assets.bucket_name, audio_assets.object_key)`.
4. Resolves the transcript location in `TRANSCRIPT_S3_BUCKET`:
   - `job.transcript_path` if present;
   - otherwise `<parent-of-checkpoint_path>/transcript.json`;
   - otherwise, when the resolved key is not `.json`/`.txt`, the most recent object ending in `/transcript.json` under `<job_id>/`.
5. Parses the transcript's `.chunks` array and builds deterministic LangChain `Document`s with `uuid5` IDs and metadata `file`, `language`, `start_sec`, `end_sec`, `asset_id`, `chunk_index`. Empty chunks are skipped.
6. Deletes existing vectors for the asset with `filter={"asset_id": "<asset_id>"}`.
7. Embeds documents in batches (`INDEXING_BATCH_SIZE`) with sleeps between batches (`INDEXING_BATCH_SLEEP_SECONDS`).
8. Sets asset status to `INDEXED`; on any exception sets `FAILED` and re-raises.

Embeddings use `GoogleGenerativeAIEmbeddings` with the configured model and dimension. The vector store is a cached `PGVectorStore` bound to `guruvaani_documents` with metadata columns `file`, `language`, `start_sec`, `end_sec`, `asset_id`, `chunk_index`.

---

## Tests

Run the test suite with:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

Test coverage:

- `tests/test_uploads.py` — upload validation, direct/multipart initiation, completion verification, abort, asset/job endpoints.
- `tests/test_indexing.py` — transcript location resolution, JSON parsing, deterministic document building, batching, delete-by-asset, status transitions, failure handling, index endpoint.
- `tests/test_rag.py` — retrieval top-k, multi-source mapping/deduplication/cap, `IDK` behavior, request validation, error sanitization, frontend helpers.

Tests use in-memory SQLite, fake S3 clients, and fake vector stores/LLM runnables; they do not call Supabase, PostgreSQL, or Gemini.

---

## Configuration Reference (Application Code)

`app/core/config.py` loads a frozen `Settings` dataclass from environment variables at import time (`load_dotenv()` is called). `get_settings()` returns the shared singleton and is used as a FastAPI dependency.

Notable defaults:

| Setting | Default |
|---|---|
| `app_name` | `GuruVaani Backend` |
| `api_v1_prefix` | `/api/v1` |
| `supabase_s3_region` | `us-east-1` |
| `transcript_s3_bucket` | `transcripts` |
| `max_upload_size_bytes` | 1024 MB |
| `multipart_threshold_bytes` | 25 MB |
| `multipart_part_size_bytes` | 10 MB (minimum 5 MB enforced) |
| `presigned_url_expiry_seconds` | 3600 |
| `embedding_model` | `gemini-embedding-2` |
| `embedding_dimensions` | 1536 |
| `chat_model` | `gemini-3.5-flash-lite` |
| `vector_table_name` | `guruvaani_documents` |
| `rag_top_k` | 3 |
| `indexing_batch_size` | 50 |
| `indexing_batch_sleep_seconds` | 35 |

---

## Operational Notes and Limitations

- **Manual indexing trigger**: transcription completion does not automatically start indexing. A user (or an API call to `POST /api/v1/uploads/{asset_id}/index`) must trigger it.
- **Synchronous indexing**: the index endpoint performs downloads, embeddings, and batch sleeps inside the HTTP request; large transcripts may exceed client timeouts.
- **Supported worker languages**: only `hi` and `mr` are accepted by the Kaggle worker, even though the upload UI lists additional language options.
- **Transcript bucket**: indexing reads the transcript from `TRANSCRIPT_S3_BUCKET`; the `guruvaani-audio` bucket stores the original audio only.
- **Vector dimension**: changing `EMBEDDING_DIMENSIONS` on an existing `guruvaani_documents` table requires recreating the table or re-embedding all rows.
- **Worker deployment artifacts**: the worker's `asr_pipeline.py`, `worker.py`, and `requirements.lock` are generated from notebook cells at runtime and are not standalone repository files.
- **Database prerequisites**: worker lease columns, RPC functions, trigger, and storage RLS policies are not included in `sql/` migrations and must be provisioned as described in `docs/guruvaani-supabase-kaggle-workflow.md`.
- **Authentication**: API endpoints currently have no authentication.
- **Secrets**: `.env` is git-ignored; never commit credentials or service-role keys. The worker explicitly rejects secret/service-role Supabase keys.

---

## Additional Documentation

- `docs/guruvaani-supabase-kaggle-workflow.md` — detailed ingestion workflow, Supabase resources, worker RPC contract, failure fixes, and operational runbook.
- `docs/indexing-and-rag.md` — design guide for wiring indexing and RAG into the backend (note: some implementation details have since evolved, e.g. multi-source RAG output and transcript path resolution).
- `E:\Projects\stitch_guruvaani_spiritual_audio_archive\guruvaani_design_system.md` — GuruVaani Archival Sanctuary design system tokens, typography, shapes, and WCAG AA guidelines implemented in `packages/ui/src/styles/globals.css` with Tailwind CSS v4.
