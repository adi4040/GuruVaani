# GuruVaani — Product Requirements Document (PRD)

| Field | Value |
|---|---|
| Product | GuruVaani |
| Document status | Draft |
| Version | 1.0 |
| Last updated | 2026-12-31 |
| Owner | GuruVaani Engineering |

---

## 1. Overview

GuruVaani is an audio retrieval and question-answering application for spiritual discourses (satsangs, pravachans, and related recordings). It converts uploaded audio into timestamped transcripts, indexes the transcript into a vector database, and lets users ask natural-language questions that are answered only from the indexed content. Every answer is grounded in retrieved transcript chunks and includes source citations (file, language, start time, end time).

The system is built as four cooperating components:

1. **Upload & asset backend** — FastAPI service that stores original audio in Supabase Storage and tracks assets and ingestion jobs in PostgreSQL.
2. **Transcription worker** — Kaggle GPU notebook that claims jobs, runs Silero VAD and AI4Bharat IndicConformer, and writes timestamped transcript JSON/SRT artifacts to Supabase Storage.
3. **Indexing pipeline** — FastAPI service that downloads finalized transcripts, embeds time-based chunks with Gemini, and stores vectors in PostgreSQL/pgvector.
4. **Retrieval & answering (RAG)** — FastAPI service and Next.js + shadcn/ui web app (Tailwind CSS v4, GuruVaani Archival Sanctuary design tokens) that answer questions with up to three cited source summaries.

---

## 2. Problem Statement

Devotional discourse archives contain hours of audio in Hindi and Marathi, often stored as unstructured recordings. Users cannot efficiently search spoken content, verify where a teaching was given, or get concise answers without listening to entire recordings.

GuruVaani addresses this by:

- Turning audio into searchable, timestamped text through GPU transcription.
- Persisting durable artifacts and job state so long-running transcription is reliable and resumable.
- Retrieving semantically relevant passages rather than relying on keyword matching.
- Producing short, grounded answers that cite the exact recording and time range.

---

## 3. Goals and Objectives

### 3.1 Product goals

- Allow an administrator to upload audio files up to 1 GB reliably.
- Transcribe uploaded audio automatically through a queue-like job workflow, with retries and resumability.
- Produce timestamped transcript artifacts (JSON and SRT) stored durably.
- Allow an operator to index a transcribed asset into a vector store with one action.
- Allow end users to ask questions and receive grounded answers with up to three source citations.
- Keep audio files and transcripts out of PostgreSQL; store only metadata and vectors there.

### 3.2 Non-goals (current scope)

- Real-time / streaming transcription.
- Live audio capture or in-browser playback of cited clips.
- Public multi-tenant authentication and authorization.
- Automatic indexing immediately after transcription.
- Support for languages beyond the worker's configured set (`hi`, `mr`).
- Editing or correcting transcripts in the UI.
- Mobile applications.

---

## 4. Target Users and Personas

| Persona | Description | Primary needs |
|---|---|---|
| **Archive administrator / uploader** | Manages the discourse library and uploads recordings. | Large-file uploads with progress, clear upload/ingestion/indexing status, retry controls. |
| **Content operator** | Monitors transcription jobs and triggers indexing. | Visibility into job status and errors, ability to start indexing for transcribed assets. |
| **End user / seeker** | Asks questions about the teachings. | Simple question box, trustworthy answer, citation with file and timestamp. |
| **Maintainer / engineer** | Operates the backend, worker, and database. | Reproducible setup, observable job state, safe retries, documented database contract. |

---

## 5. Key User Stories

1. As an administrator, I want to upload a large audio file directly to cloud storage without routing the file through the API server, so uploads are fast and reliable.
2. As an administrator, I want the upload to be verified (size, optional checksum) before it is marked complete, so corrupted uploads are rejected.
3. As an operator, I want an ingestion job to be created automatically after upload, so I do not have to trigger transcription manually.
4. As an operator, I want transcription to survive worker interruptions by resuming from checkpoints, so long recordings are not restarted from the beginning.
5. As an operator, I want transcription to process jobs atomically with leases, so two workers do not process the same job and stalled workers do not write late results.
6. As an operator, I want to see the ingestion status, asset status, language, storage paths, and errors for every uploaded file.
7. As an operator, I want to trigger indexing for a transcribed file and see its status change to indexing and then indexed (or failed).
8. As an end user, I want to ask a question in natural language and receive a concise answer grounded only in the indexed transcripts.
9. As an end user, I want each answer to show which recording and time range it came from, so I can verify the source.
10. As an end user, I want the system to say "IDK" rather than hallucinate when the indexed content does not contain an answer.

---

## 6. Scope

### 6.1 In scope

- Direct (single-request) and multipart pre-signed uploads to Supabase S3.
- Upload validation: extension allowlist, maximum size, filename sanitization, UUID-based object keys.
- Asset lifecycle tracking in `audio_assets`.
- Ingestion job creation and lifecycle tracking in `ingestion_jobs`.
- Kaggle GPU transcription worker with:
  - PostgreSQL-backed atomic job claiming.
  - Lease, heartbeat, and lease-token validation.
  - Resumable checkpoints.
  - Silero VAD and AI4Bharat IndicConformer ASR.
  - Timestamped segment and chunk output, JSON and SRT upload.
- Manual indexing of transcribed assets with Gemini embeddings into PostgreSQL/pgvector.
- RAG query endpoint returning up to three summaries with citation metadata.
- Next.js (App Router) + TypeScript web UI (`apps/web`) composed from shared shadcn/ui primitives and Tailwind CSS v4 tokens (`packages/ui`, following GuruVaani Archival Sanctuary) with Ask GuruVaani (`/`), Discourse Library (`/library`), and Upload Discourse (`/upload`) pages.
- Local test suite covering uploads, indexing, and RAG.

### 6.2 Out of scope (for this release)

- Authentication/authorization on API or UI.
- Automatic post-transcription indexing.
- Background job queue for indexing.
- Language filtering or file filtering in RAG queries.
- Transcript editing, search highlighting, or audio playback.
- Deletion of assets, jobs, or vectors through the API.
- Additional language support beyond the worker's mapping.
- CI/CD for the backend (only the Kaggle worker workflow exists).

---

## 7. Functional Requirements

### 7.1 Upload and asset management

| ID | Requirement | Priority |
|---|---|---|
| FR-UPL-01 | The system shall validate uploaded filenames, rejecting empty names and disallowed extensions. Allowed extensions: `.mp3`, `.wav`, `.m4a`, `.ogg`, `.flac`, `.aac`, `.mpeg`, `.json`, `.txt`. | Must |
| FR-UPL-02 | The system shall reject uploads whose declared size exceeds the configured maximum (default 1024 MB) with HTTP 413. | Must |
| FR-UPL-03 | The system shall create an `audio_assets` row with status `uploading` before returning upload URLs. | Must |
| FR-UPL-04 | The system shall store uploads using ASCII UUID-based object keys of the form `audio/YYYY/MM/<asset_id><extension>` while preserving the original filename as metadata. | Must |
| FR-UPL-05 | For files at or below the multipart threshold (default 25 MB), the system shall issue a single pre-signed PUT URL. | Must |
| FR-UPL-06 | For files above the multipart threshold, the system shall create a multipart upload, compute a valid part size (minimum 5 MB, at most 10,000 parts), and issue pre-signed part URLs. | Must |
| FR-UPL-07 | On completion, the system shall assemble multipart parts (if applicable), verify the stored object size against the declared size, and mark the asset `uploaded` on success or `failed` on mismatch/error. | Must |
| FR-UPL-08 | On completion, the system shall create a `PENDING` `ingestion_jobs` row for the asset if one does not already exist, using the selected language and original filename. | Must |
| FR-UPL-09 | The system shall support aborting an upload, aborting any active multipart upload, and marking the asset `aborted`. | Must |
| FR-UPL-10 | The system shall allow listing audio assets newest-first, filtered optionally by status (case-insensitive) and limited to a configurable maximum (default 50, max 200). | Must |
| FR-UPL-11 | The upload UI shall accept an optional SHA-256 checksum and display upload progress for direct and multipart uploads. | Should |

**Validation and error requirements**

- Initiation returns 400 for unsupported file types or missing filename, 413 for oversize, and 500 if storage configuration is missing.
- Completion returns 404 for unknown asset, 409 for aborted assets, and 400 for missing multipart parts or size mismatch.
- Storage failures return 502 with context.

### 7.2 Ingestion and transcription

| ID | Requirement | Priority |
|---|---|---|
| FR-ING-01 | The worker shall verify its database contract before claiming work: role is `guruvaani_worker`, required columns exist, and all required RPC functions exist and are executable. | Must |
| FR-ING-02 | The worker shall verify GPU availability, ONNX Runtime provider, model loading, and a dummy inference run before claiming a job. | Must |
| FR-ING-03 | The worker shall claim one job atomically using `claim_ingestion_job` with a lease duration (default 1800 s) and maximum attempts (default 3). | Must |
| FR-ING-04 | The worker shall download the source audio from Supabase Storage using authenticated Storage REST calls, verifying downloaded length and retrying transient failures. | Must |
| FR-ING-05 | The worker shall reject unsupported languages; accepted values map to `hi` and `mr` (including aliases `hindi`, `marathi`). | Must |
| FR-ING-06 | The worker shall normalize audio to mono, 16 kHz PCM WAV using FFmpeg. | Must |
| FR-ING-07 | The worker shall detect speech spans with Silero VAD using the configured threshold, maximum speech duration, minimum silence, padding, and merge gap. | Must |
| FR-ING-08 | The worker shall transcribe each speech span with AI4Bharat IndicConformer (`ai4bharat/indic-conformer-600m-multilingual`) using the RNNT decoder. | Must |
| FR-ING-09 | The worker shall store segment-level records with `start`, `end`, and `text`. | Must |
| FR-ING-10 | The worker shall generate time-based chunks with a target maximum window of 75 seconds and 15 seconds of overlap, and include them in the transcript JSON. | Must |
| FR-ING-11 | The worker shall generate an SRT file from the same timestamped segments. | Must |
| FR-ING-12 | The worker shall persist the transcript JSON with source filename, language, duration, configuration, source size, segments, and chunks. | Must |
| FR-ING-13 | The worker shall update job status to `DOWNLOADING`, `TRANSCRIBING`, and `TRANSCRIBED` as it progresses, using lease-token-checked RPCs. | Must |
| FR-ING-14 | The worker shall run a background heartbeat thread (default interval 300 s) and stop processing if lease ownership is lost or expired. | Must |
| FR-ING-15 | The worker shall upload checkpoints every 20 completed speech pieces as insert-only objects under `<job_id>/attempts/<attempt_id>/transcript.partial-NNNNN.json` and save the checkpoint pointer through `worker_save_checkpoint`. | Must |
| FR-ING-16 | On retry, the worker shall load the longest valid checkpoint (local or remote) and accept it only when audio SHA-256, language, VAD/decoder configuration, model name, and model revision match. | Must |
| FR-ING-17 | The worker shall upload final transcript and SRT objects insert-only and verify each upload by downloading it back and comparing SHA-256. | Must |
| FR-ING-18 | The worker shall finalize jobs by calling `worker_finalize_job` with the job ID, lease token, output paths, byte sizes, and integer attempt number. | Must |
| FR-ING-19 | On failure before finalization, the worker shall record `FAILED` with a scrubbed error message if it still owns the lease; on uncertain finalization it shall not overwrite the job with `FAILED`. | Must |
| FR-ING-20 | The worker shall scrub secret values from all printed/logged output and error messages. | Must |
| FR-ING-21 | The worker shall reject Supabase secret/service-role keys and require a publishable/anon key plus a dedicated Auth user. | Must |
| FR-ING-22 | When a job transitions to `TRANSCRIBED`, the database trigger (when installed) shall set the matching `audio_assets` row to `Ingested`. | Should |
| FR-ING-23 | The system shall provide a health check endpoint at `GET /health`. | Must |

**Job state model**

```text
PENDING -> CLAIMED -> DOWNLOADING -> TRANSCRIBING -> TRANSCRIBED
                                                 \-> FAILED
```

Expired leases become eligible for retry up to the maximum attempt count.

### 7.3 Transcript storage and indexing

| ID | Requirement | Priority |
|---|---|---|
| FR-IDX-01 | Indexing shall be triggered by `POST /api/v1/uploads/{asset_id}/index` and shall return the updated asset record. | Must |
| FR-IDX-02 | Indexing shall return immediately without changes if the asset is already `INDEXED`. | Must |
| FR-IDX-03 | Indexing shall return HTTP 409 if the asset is already `INDEXING` or is locked by another indexing request (`FOR UPDATE SKIP LOCKED`). | Must |
| FR-IDX-04 | Indexing shall set the asset status to `INDEXING` before downloading or embedding, and commit this state before doing external work. | Must |
| FR-IDX-05 | Indexing shall locate the associated `ingestion_jobs` row by matching `audio_assets.bucket_name`/`object_key` with `ingestion_jobs.bucket_name`/`storage_path`, and fail if no job exists. | Must |
| FR-IDX-06 | Indexing shall resolve the transcript location in the transcript bucket using, in order: `job.transcript_path`, the parent of `job.checkpoint_path` plus `transcript.json`, or discovery of the latest `transcript.json` object under `<job_id>/`. | Must |
| FR-IDX-07 | Indexing shall download transcript bytes from Supabase S3 and validate that the payload is valid UTF-8 JSON containing a non-empty `chunks` list. | Must |
| FR-IDX-08 | Indexing shall index `.chunks` (not `.segments`), skip empty chunk text, and preserve source order. | Must |
| FR-IDX-09 | Each document shall have a deterministic UUID5 ID derived from `asset_id` and chunk index. | Must |
| FR-IDX-10 | Each document's metadata shall include `file`, `language`, `start_sec`, `end_sec`, `asset_id`, and `chunk_index`. | Must |
| FR-IDX-11 | Indexing shall delete existing vectors for the asset (`filter={"asset_id": "<asset_id>"}`) before inserting new vectors, making re-indexing safe. | Must |
| FR-IDX-12 | Indexing shall embed documents in batches of `INDEXING_BATCH_SIZE` (default 50) and pause `INDEXING_BATCH_SLEEP_SECONDS` (default 35 s) between batches. | Must |
| FR-IDX-13 | Indexing shall mark the asset `INDEXED` only after all batches are stored; on any error it shall mark the asset `FAILED` and propagate the error. | Must |
| FR-IDX-14 | Transcript download errors shall map to 404 for missing objects and 502 for other storage failures. | Must |
| FR-IDX-15 | API validation errors during indexing shall map to 422, configuration errors to 500, and other failures to 502 with a sanitized message. | Must |

**Indexed metadata model (`guruvaani_documents`)**

| Column | Type | Purpose |
|---|---|---|
| `langchain_id` | UUID primary key | Deterministic document ID |
| `content` | TEXT | Chunk text |
| `embedding` | vector(1536) | Gemini embedding |
| `file` | TEXT | Original filename |
| `language` | TEXT | Language code |
| `start_sec` | DOUBLE PRECISION | Chunk start time |
| `end_sec` | DOUBLE PRECISION | Chunk end time |
| `asset_id` | UUID (FK to `audio_assets`, cascade delete) | Asset identity |
| `chunk_index` | INTEGER (>= 0) | Chunk order within asset |
| `langchain_metadata` | JSONB | Optional LangChain metadata payload |

A unique partial index on `(asset_id, chunk_index)` prevents duplicate chunks per asset.

### 7.4 Retrieval and answering (RAG)

| ID | Requirement | Priority |
|---|---|---|
| FR-RAG-01 | `POST /api/v1/rag/query` shall accept a `question` string between 1 and 2000 characters; whitespace-only questions shall be rejected with HTTP 422. | Must |
| FR-RAG-02 | The system shall retrieve the top `RAG_TOP_K` (default 3) similar chunks from the vector store using the question. | Must |
| FR-RAG-03 | If retrieval returns no chunks, the system shall return `answer="IDK"` with an empty `sources` list without calling the chat model. | Must |
| FR-RAG-04 | Otherwise, the system shall invoke Gemini with structured output requiring a list of at most three distinct source summaries, each with a `doc_id` and `summary`. | Must |
| FR-RAG-05 | The prompt shall instruct the model to answer only from provided context, not invent content, cite chunk IDs, avoid duplicate IDs, and return an empty source list when the context is insufficient. | Must |
| FR-RAG-06 | Each non-IDK summary shall begin with "Swamiji says ..". | Should |
| FR-RAG-07 | The system shall discard sources whose `doc_id` is not among the retrieved chunks, duplicate `doc_id`s, or summaries that are blank or equal to `IDK`. | Must |
| FR-RAG-08 | The system shall cap sources at three and enrich each with `file`, `language`, `start_sec`, and `end_sec` from the corresponding chunk metadata. | Must |
| FR-RAG-09 | If no valid sources remain, the system shall return `answer="IDK"` and an empty `sources` list. | Must |
| FR-RAG-10 | If valid sources exist, the response shall set `answer` to `null` and return the enriched `sources` list. | Must |
| FR-RAG-11 | Provider or pipeline exceptions shall be sanitized: configuration (`RuntimeError`) errors return 500 with the message; other failures return 502 with a generic detail. | Must |

**Response contract**

```json
{
  "answer": null,
  "sources": [
    {
      "doc_id": 1,
      "summary": "Swamiji says ..",
      "file": "discourse.mp3",
      "language": "hi",
      "start_sec": 10.5,
      "end_sec": 42.0
    }
  ]
}
```

```json
{
  "answer": "IDK",
  "sources": []
}
```

### 7.5 Web UI (`apps/web` + `packages/ui`, Tailwind CSS v4)

| ID | Requirement | Priority |
|---|---|---|
| FR-UI-01 | The app shall provide three navigable pages: Upload Discourse (`/upload`), Discourse Library (`/library`), and Ask GuruVaani (`/`). | Must |
| FR-UI-02 | The Upload page shall initiate uploads via the backend, restrict language to `hi`/`mr`, upload to pre-signed URLs using direct or multipart mode with part-by-part progress, complete the upload, and notify the backend to abort on cancellation/failure. | Must |
| FR-UI-03 | The Discourse Library page shall list ingestion jobs (filterable by ingestion status) and join them with audio asset records by `(bucket_name, object_key/storage_path)` to display two-tier semantic `state-*` badges with icons. | Must |
| FR-UI-04 | The Discourse Library page shall show an **Index for Search** button only when the ingestion job is `TRANSCRIBED` and the linked asset is not `INDEXING` or `INDEXED`. | Must |
| FR-UI-05 | Triggering indexing shall show a pending state, call the index endpoint with a 600-second timeout, gracefully handle HTTP 409 conflicts, and display success/error feedback. | Must |
| FR-UI-06 | The Ask GuruVaani page shall submit a non-empty question to the RAG endpoint, render up to three cited source cards with formatted `MM:SS`/`HH:MM:SS` timestamps and duration, or display a serene "No Grounded Answer Found" empty state (never raw `"IDK"`). | Must |
| FR-UI-07 | The sidebar shall display a live backend health indicator backed by `GET /health` and the configured `NEXT_PUBLIC_API_BASE_URL`. | Should |
| FR-UI-08 | All UI styling shall use Tailwind CSS v4 and the GuruVaani Archival Sanctuary design tokens defined in `packages/ui/src/styles/globals.css` (Deep Terracotta `#6E2517`, Warm Ochre `#7A5828`, Forest Sage `#2F4234`, parchment surfaces, `state-*` pipeline pairs, Crimson Pro / PT Sans / Spline Sans Mono + Devanagari fallbacks). | Must |

### 7.6 Ingestion job inspection API

| ID | Requirement | Priority |
|---|---|---|
| FR-JOB-01 | The system shall expose a list endpoint for ingestion jobs ordered newest-first, optionally filtered by exact job status, with a limit of 1–200 (default 50). | Must |
| FR-JOB-02 | The system shall expose a single-job lookup by UUID returning 404 when absent. | Must |
| FR-JOB-03 | Job responses shall include `id`, `file_name`, `bucket_name`, `storage_path`, `language`, `status`, `error_message`, `created_at`, and `updated_at`. | Must |

### 7.7 Automation

| ID | Requirement | Priority |
|---|---|---|
| FR-AUTO-01 | The repository shall provide a GitHub Actions workflow that pushes and runs the Kaggle worker on manual dispatch or a `new_audio_uploaded` repository dispatch event. | Should |
| FR-AUTO-02 | The workflow shall monitor the Kaggle kernel and fail on ERROR/FAILED status or timeout. | Should |

---

## 8. Non-Functional Requirements

### 8.1 Reliability and durability

- Original audio and all transcripts/checkpoints shall live in durable private Supabase Storage buckets; Kaggle local disk is temporary.
- PostgreSQL shall be the source of truth for asset and job state and object references.
- Ingestion shall be crash-tolerant via leases, heartbeats, attempt limits, and resumable identity-checked checkpoints.
- Uploads shall be verified before completion; final transcript uploads shall be read-back verified by SHA-256.
- Indexing shall be idempotent: existing vectors for an asset are deleted before re-insertion and document IDs are deterministic.

### 8.2 Security and privacy

- Supabase buckets shall be private.
- The backend uses Supabase S3 credentials; the worker uses a dedicated Auth user with UUID-scoped Storage RLS policies and an anon/publishable key. Service-role/secret keys are rejected by the worker.
- The worker connects to PostgreSQL through a restricted `guruvaani_worker` role with execute rights on `SECURITY DEFINER` RPCs only.
- Secrets shall be loaded from environment variables or Kaggle Secrets and never printed; worker error output is scrubbed.
- Provider errors shall be sanitized before reaching clients.
- `.env` files shall never be committed.

### 8.3 Performance

- Uploads up to 1 GB shall be supported; files over 25 MB use multipart upload.
- Direct uploads bypass the API server.
- Embedding batches are configurable to respect Gemini rate limits; default pacing is 50 chunks per batch with a 35-second pause.
- RAG queries retrieve a small top-k (default 3) to keep latency and token usage bounded.
- Transcription runs on GPU and loads models once per worker execution before claiming jobs.

### 8.4 Maintainability and testability

- Backend, indexing, RAG, upload workflow, and frontend helpers shall be covered by automated `unittest` tests using fakes for external services.
- Vector store and embedding/chat clients shall be cached per process rather than constructed per request.
- Transcript location conventions shall be centralized in one resolver function.
- The transcript-to-asset linkage shall use `(bucket_name, object_key/storage_path)` and not assume shared UUIDs.

### 8.5 Compatibility

- PostgreSQL with pgvector (Supabase).
- Python 3.12+ for backend/frontend; worker uses a pinned Python 3.12 environment.
- Windows development is supported (event loop policy adjusted for sync PGVectorStore usage).
- Only `hi` and `mr` languages are supported by the transcription worker in this release.

---

## 9. System Architecture and Data Flow

### 9.1 Components

| Component | Technology | Responsibility |
|---|---|---|
| Backend API | FastAPI, SQLAlchemy, boto3, langchain-postgres, langchain-google-genai | Upload orchestration, asset/job endpoints, indexing, RAG |
| Frontend | Streamlit, requests | Upload UI, status dashboard, question answering |
| Worker | Kaggle notebook, psycopg, requests, torch, transformers, onnxruntime-gpu, silero-vad, ffmpeg | Audio download, preprocessing, VAD, ASR, checkpoints, artifact upload, job finalization |
| Metadata store | Supabase PostgreSQL | `audio_assets`, `ingestion_jobs` |
| Vector store | Supabase PostgreSQL + pgvector | `guruvaani_documents` |
| Object storage | Supabase Storage (`guruvaani-audio`, `transcripts`) | Original audio, checkpoints, transcript JSON/SRT |
| AI services | Google Gemini | Embeddings and structured chat output |
| Model hosting | Hugging Face / Silero | IndicConformer weights and VAD model |
| Automation | GitHub Actions + Kaggle CLI | Triggers and monitors worker notebook execution |

### 9.2 Primary data flows

**Upload**

```text
Admin -> Streamlit -> POST /uploads/initiate -> audio_assets(uploading)
Admin -> Streamlit -> PUT pre-signed URL(s) -> Supabase Storage
Admin -> Streamlit -> POST /uploads/{id}/complete
  -> verify size -> audio_assets(uploaded) -> ingestion_jobs(PENDING)
```

**Transcription**

```text
Worker -> check_contract -> Storage login -> load models
Worker -> claim_ingestion_job -> job row + lease token
Worker -> download audio -> DOWNLOADING
Worker -> VAD + ASR -> TRANSCRIBING
Worker -> resume/save checkpoints every 20 pieces
Worker -> upload transcript.json + transcript.srt (verified)
Worker -> worker_finalize_job -> ingestion_jobs(TRANSCRIBED)
DB trigger -> audio_assets(Ingested)
```

**Indexing**

```text
Operator -> Streamlit Index button -> POST /uploads/{id}/index
  -> lock asset -> audio_assets(INDEXING)
  -> find ingestion_job -> download transcript JSON
  -> parse chunks -> embed batches -> delete old vectors -> insert vectors
  -> audio_assets(INDEXED) or FAILED
```

**Query**

```text
User -> Streamlit Ask page -> POST /rag/query
  -> similarity_search(top_k)
  -> Gemini structured output (<=3 sources)
  -> validate/dedupe/cap + map metadata
  -> response with cited summaries or IDK
```

---

## 10. Data Model

### 10.1 `audio_assets`

Tracks the logical uploaded asset independently of processing attempts.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | Generated by backend |
| `bucket_name` | TEXT | Storage bucket containing the original |
| `object_key` | TEXT | Relative object key (`audio/YYYY/MM/<uuid><ext>`) |
| `original_filename` | TEXT | User-facing filename |
| `content_type` | TEXT | MIME type |
| `expected_size_bytes` | BIGINT | Declared size (> 0) |
| `actual_size_bytes` | BIGINT | Verified stored size |
| `checksum` | TEXT | Optional client-supplied SHA-256 |
| `status` | TEXT | Case-insensitive states: `pending`, `uploading`, `uploaded`, `ingested`, `processing`, `indexing`, `indexed`, `failed`, `aborted` |
| `created_at`, `updated_at` | TIMESTAMPTZ | Auto-managed timestamps |

Unique constraint on `(bucket_name, object_key)`; index on `(status, created_at DESC)`; `updated_at` maintained by trigger.

### 10.2 `ingestion_jobs`

Tracks an attempt to transcribe an asset.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | Generated on upload completion |
| `file_name` | TEXT | Original/display filename |
| `bucket_name` | TEXT | Audio bucket |
| `storage_path` | TEXT | Audio object key relative to bucket |
| `language` | TEXT | ASR language (`hi`, `mr`) |
| `status` | TEXT | `PENDING`, `CLAIMED`, `DOWNLOADING`, `TRANSCRIBING`, `TRANSCRIBED`, `FAILED` |
| `error_message` | TEXT | Last processing error |
| `checkpoint_path` | TEXT | Latest checkpoint object key |
| `transcript_path` | TEXT | Final transcript JSON object key |
| `created_at`, `updated_at` | TIMESTAMPTZ | Auto-managed timestamps |

Unique constraint on `(bucket_name, storage_path)`; indexes on `(status, created_at DESC)` and `storage_path`.

Worker lease/output fields provisioned in the live database (not fully represented in the local ORM) include `worker_id`, `lease_token`, `claimed_at`, `lease_expires_at`, `attempt_count`, `srt_path`, `transcript_bytes`, `srt_bytes`, and `completed_at`.

### 10.3 Transcript artifacts

Final JSON shape:

```json
{
  "file": "discourse.mp3",
  "language": "hi",
  "duration": 123.4,
  "config": {"threshold": 0.4, "max_speech": 15, "min_silence_ms": 500, "pad_ms": 200, "merge_gap": 0.6, "decoder": "rnnt"},
  "size": 1234567,
  "segments": [{"start": 2.46, "end": 3.88, "text": "..."}],
  "chunks": [{"start": 2.46, "end": 71.88, "text": "..."}]
}
```

Object keys in the `transcripts` bucket:

```text
<job_id>/attempts/<attempt_id>/transcript.partial-NNNNN.json
<job_id>/attempts/<attempt_id>/transcript.json
<job_id>/attempts/<attempt_id>/transcript.srt
```

---

## 11. API Specification Summary

| Method | Endpoint | Auth | Request | Success response |
|---|---|---|---|---|
| `GET` | `/health` | None | — | Health payload |
| `GET` | `/api/v1/uploads` | None | Optional `status`, `limit` | `AudioAssetResponse[]` |
| `POST` | `/api/v1/uploads/initiate` | None | `UploadInitiateRequest` | `201 UploadInitiateResponse` |
| `POST` | `/api/v1/uploads/{asset_id}/complete` | None | `UploadCompleteRequest` | `AudioAssetResponse` |
| `POST` | `/api/v1/uploads/{asset_id}/abort` | None | `UploadAbortRequest` | `AudioAssetResponse` |
| `GET` | `/api/v1/uploads/{asset_id}` | None | — | `AudioAssetResponse` |
| `POST` | `/api/v1/uploads/{asset_id}/index` | None | — | `AudioAssetResponse` |
| `GET` | `/api/v1/ingestion-jobs` | None | Optional `status`, `limit` | `IngestionJobResponse[]` |
| `GET` | `/api/v1/ingestion-jobs/{job_id}` | None | — | `IngestionJobResponse` |
| `POST` | `/api/v1/rag/query` | None | `RagQueryRequest` | `RagQueryResponse` |

Common error codes: 400 validation/multipart/size mismatch, 404 not found, 409 conflict (aborted completion or indexing in progress/locked), 413 oversize upload, 422 invalid payload or indexing input, 500 configuration error, 502 external storage/provider failure.

---

## 12. Success Metrics

| Metric | Target | Measurement |
|---|---|---|
| Upload completion rate | >= 99% for valid files | Completed uploads / initiated uploads |
| Ingestion success rate | >= 95% of claimed jobs reach `TRANSCRIBED` within max attempts | Job status aggregation |
| Transcription resumability | Interrupted jobs resume from the last valid checkpoint without re-transcribing completed spans | Worker logs / checkpoint artifacts |
| RAG grounding | No answers returned when no retrieved sources are valid (`IDK` path) | RAG unit tests and response logs |
| Citation completeness | 100% of returned sources include file, language, start, and end metadata | API response checks |
| Indexing idempotency | Re-indexing the same asset does not produce duplicate vectors | Unique index + delete-before-add behavior |
| Test suite health | All backend unit tests pass on change | `unittest discover -s tests` |

---

## 13. Assumptions and Dependencies

- Supabase project provides PostgreSQL with pgvector, two private Storage buckets, S3 access keys, and Auth users.
- Storage RLS policies permit the worker Auth user to read audio and read/write transcripts.
- PostgreSQL RPCs and lease columns described in `docs/guruvaani-supabase-kaggle-workflow.md` are provisioned in the target database.
- Kaggle environment provides GPU, Internet access, ffmpeg, and sufficient disk for audio, models, and outputs.
- Hugging Face model access is granted via `HF_TOKEN`.
- Gemini API quota is sufficient for configured embedding batch size and sleep interval.
- `guruvaani_documents` exists with columns compatible with `PGVectorStore` and migration `004`.
- Model names and embedding dimensions remain consistent with the vector table definition.

---

## 14. Known Gaps and Constraints (Current Implementation)

These are current-state observations to account for in operations and future planning; they are not new requirements.

1. **Manual indexing only** — transcription completion does not automatically index assets; an operator must click Index or call the endpoint.
2. **Synchronous indexing** — the index request performs S3 download, embedding, and rate-limit sleeps within one HTTP request; large transcripts may exceed the UI's 600-second timeout.
3. **Worker language mismatch with UI** — the upload UI offers `hi`, `en`, `gu`, `mr`, `sa`, while the worker only accepts `hi` and `mr`; other languages will fail after claim.
4. **Non-audio upload types** — `.json` and `.txt` are accepted by upload validation and create ingestion jobs, but the worker rejects them as unsupported audio extensions.
5. **Index trigger not status-gated** — the index endpoint does not require the asset to be `INGESTED`/`TRANSCRIBED`; the UI gates the button, but direct API calls can index too early and mark the asset `FAILED`.
6. **Database contract not fully in repo** — worker lease columns, RPC definitions, status-sync trigger, and storage policies are documented but not included in `sql/` migrations.
7. **Vector table creation** — no migration creates `guruvaani_documents`; migration `004` assumes it exists.
8. **Worker code lives in notebook cells** — `asr_pipeline.py`, `worker.py`, and `requirements.lock` are generated at runtime and not committed as standalone files.
9. **Kaggle metadata GPU disabled** — `kaggle_worker/kernel-metadata.json` declares `enable_gpu: false`, while the worker requires CUDA; the workflow does not override this.
10. **No authentication** — all API endpoints and the Streamlit app are unauthenticated.
11. **No metadata filtering in RAG** — queries cannot currently be filtered by language or file; all indexed chunks compete in one global top-k retrieval.
12. **Mixed status casing** — backend writes lowercase upload/failure statuses, indexing writes uppercase statuses, and the documented trigger writes title case; database constraints are case-insensitive, but future exact-match logic must normalize.
13. **Documentation drift** — parts of `docs/indexing-and-rag.md` describe an earlier single-source RAG and different transcript resolution; the README reflects current behavior.
14. **No asset/vector deletion API** — `delete_asset_vectors` exists as a service function but is not exposed.
15. **No automatic workflow dispatch** — nothing in the backend emits the `new_audio_uploaded` repository dispatch event consumed by the GitHub Action.

---

## 15. Future Considerations

Candidate improvements beyond the current release:

- Automatic indexing triggered when an asset reaches `Ingested`.
- Background worker/queue for indexing so API requests return immediately.
- Language and file filters in RAG requests and UI.
- Authentication and role-based access for administrators, operators, and end users.
- Restrict upload languages and file types to those the worker supports, or add transcriber support for additional languages.
- Commit worker Python scripts and SQL RPC migrations to the repository for reproducible deployment.
- Enable GPU and verify job completion in the Kaggle automation workflow.
- Audio clip playback for citations using start/end timestamps.
- Transcript correction/editing workflow and re-indexing after edits.
- Deletion endpoints for assets, jobs, and vectors.
- Observability: structured job metrics, transcription duration, failure dashboards, and RAG citation quality tracking.

---

## 16. Release Criteria

A release is considered ready when:

- All SQL migrations in `sql/` are applied and the worker database contract (role, columns, RPCs, trigger, RLS) is verified.
- A sample audio file can be uploaded through the Streamlit UI (both direct and multipart paths), transcribed by the worker, marked `TRANSCRIBED`, and marked `Ingested` on its asset.
- Indexing the transcribed asset stores vectors in `guruvaani_documents` with `asset_id`, `chunk_index`, and timestamp metadata, and sets the asset to `INDEXED`.
- `POST /api/v1/rag/query` returns up to three cited summaries for an answerable question and `IDK` for an unanswerable one.
- The Streamlit Ask page renders citations with file, language, and start/end times.
- The backend test suite passes.
