# AGENTS.md - GuruVaani Monorepo

This file is the authoritative engineering specification for AI coding agents (including Antigravity) working in the **GuruVaani** repository. Read this file completely before planning, scaffolding, or editing code.

---

## 1. Project Overview

**GuruVaani** is an audio retrieval and question-answering system for spiritual discourses with four pipeline stages:

1. **Upload:** FastAPI creates `audio_assets` / `ingestion_jobs` records and issues Supabase S3 pre-signed URLs for direct or multipart uploads.
2. **Transcription:** A GPU/CPU Kaggle worker claims `PENDING` jobs via PostgreSQL RPCs, runs Silero VAD + `ai4bharat/indic-conformer-600m-multilingual`, and writes `transcript.json` and `transcript.srt` to Supabase Storage.
3. **Indexing:** FastAPI downloads the finalized transcript JSON, embeds time-windowed chunks with Gemini, and stores vectors in Supabase PostgreSQL (`pgvector` via `langchain-postgres`).
4. **RAG Q&A:** FastAPI retrieves top chunks and returns up to 3 grounded summaries with citation metadata (`file`, `language`, `start_sec`, `end_sec`) to the web UI.

**Migration Status:** The legacy Streamlit frontend (`frontend/app.py`, `.streamlit/`) has been replaced by a **Next.js (App Router) + TypeScript** frontend inside a **pnpm monorepo**, with **shadcn/ui** and **Tailwind CSS v4** design tokens housed in `packages/ui`.

---

## 2. Hard Rules (Non-Negotiable)

- **Package Manager:** Use **`pnpm` exclusively** for all JavaScript/TypeScript dependencies and scripts. NEVER run `npm install`, `yarn`, or `npx` (use `pnpm dlx`). NEVER commit `package-lock.json` or `yarn.lock`.
- **Workspace Scripts First:** Always invoke dev, build, lint, typecheck, test, and UI generation via root `pnpm` scripts (see Section 4).
- **Direct Next.js → FastAPI Architecture:** Next.js communicates directly with the FastAPI backend. Do NOT introduce Express.js or a redundant Node API middleware layer.
- **shadcn/ui Ownership:** ALL shadcn/ui primitives MUST live in `packages/ui`. NEVER initialize `components.json` or install shadcn primitives directly inside `apps/web`.
- **No Secrets in Client Code:** Never expose Supabase S3 keys, database URLs, service-role keys, or Gemini API keys via `NEXT_PUBLIC_*` environment variables.
- **Do Not Break the Worker Contract:** Do NOT move or alter `kaggle_worker/`, `sql/`, or `.github/workflows/kaggle-ingestion.yml` unless explicitly requested in the task.
- **Immutable Ingestion Records:** Backend code must treat `ingestion_jobs` as immutable; indexing reads it solely to locate transcript artifacts.

---

## 3. Monorepo Directory Structure

Follow this exact target layout during and after the migration:

```text
.
├── AGENTS.md
├── package.json                    # Root workspace scripts & dev tooling (private: true)
├── pnpm-workspace.yaml             # Declares apps/* and packages/*
├── pnpm-lock.yaml                  # Single source of truth for JS/TS lockfile
├── .env.example                    # Documented backend + frontend env vars
│
├── apps/
│   ├── web/                        # Next.js (App Router) + TypeScript + Tailwind CSS
│   │   ├── package.json            # "@guruvaani/web", depends on "@guruvaani/ui": "workspace:*"
│   │   ├── next.config.ts          # MUST include transpilePackages: ["@guruvaani/ui"]
│   │   ├── tsconfig.json           # Extends shared base config; strict: true
│   │   └── src/
│   │       ├── app/                # App Router pages & layouts
│   │       ├── components/         # Feature-level components (Ask, Library, Upload)
│   │       ├── lib/                # API client, upload manager, formatting helpers
│   │       └── types/              # API/domain TypeScript types (synced with FastAPI OpenAPI)
│   │
│   └── api/                        # FastAPI backend (migrated from root app/, tests/)
│       ├── app/
│       │   ├── main.py             # FastAPI entry point + CORS for apps/web
│       │   ├── api/routes/         # upload.py, jobs.py, rag.py, health.py
│       │   ├── core/config.py
│       │   ├── db/                 # models.py, session.py
│       │   ├── schemas/            # upload.py, rag.py (OpenAPI source of truth)
│       │   └── services/           # storage.py, s3_storage.py, indexing.py, rag.py
│       ├── tests/                  # test_uploads.py, test_indexing.py, test_rag.py
│       └── requirements.txt
│
├── packages/
│   ├── ui/                         # Shared shadcn/ui component library ("@guruvaani/ui")
│   │   ├── package.json            # Exports ./components/*, ./lib/utils, ./styles/globals.css
│   │   ├── components.json         # shadcn/ui CLI config scoped to packages/ui
│   │   ├── tsconfig.json
│   │   └── src/
│   │       ├── components/         # shadcn primitives (button.tsx, card.tsx, badge.tsx, etc.)
│   │       ├── hooks/              # Shared UI hooks
│   │       ├── lib/utils.ts        # cn() helper (clsx + tailwind-merge)
│   │       └── styles/globals.css  # Design tokens, Tailwind directives, CSS variables
│   │
│   └── typescript-config/          # (Optional) Shared tsconfig bases (base.json, nextjs.json, react-library.json)
│
├── design/                         # Design handoff assets (e.g., design/stitch/DESIGN.md)
├── kaggle_worker/                  # Kaggle ASR worker notebook & kernel metadata (DO NOT MOVE)
├── sql/                            # Ordered Supabase PostgreSQL migrations (001–005+)
├── docs/                           # Architecture & pipeline documentation
├── experiments/                    # Standalone historical experiments
├── transcripts/                    # Sample JSON/SRT fixtures
└── .github/workflows/              # CI & Kaggle ingestion dispatch workflows
```

### Legacy Removal Policy

- `frontend/app.py` and `.streamlit/config.toml` have been **deleted** now that `apps/web` provides Upload, Discourse Library/Indexing, and Ask GuruVaani (and `streamlit` has been removed from `apps/api/requirements.txt`). Do not re-introduce Streamlit artifacts.

---

## 4. `pnpm` Workspace & Scripts Standard

Root `pnpm-workspace.yaml` MUST include:

```yaml
packages:
  - "apps/*"
  - "packages/*"
```

Root `package.json` MUST expose standardized scripts so agents never guess package paths or tool invocations:

| Command                   | Purpose                                                                              |
| :------------------------ | :----------------------------------------------------------------------------------- |
| `pnpm dev`                | Run Next.js (`apps/web`) and FastAPI (`apps/api`) concurrently for local development |
| `pnpm dev:web`            | `pnpm --filter @guruvaani/web dev`                                                   |
| `pnpm dev:api`            | Launch FastAPI via `uvicorn` using the Python 3.12+ virtualenv in `apps/api`         |
| `pnpm build`              | Build all workspace packages and `apps/web` (`pnpm -r build`)                        |
| `pnpm lint`               | Run linting across all JS/TS workspaces (`pnpm -r lint`)                             |
| `pnpm typecheck`          | Run `tsc --noEmit` across all JS/TS workspaces (`pnpm -r typecheck`)                 |
| `pnpm test:api`           | Run `unittest` suite in `apps/api` (`node scripts/run-api.mjs test`)                 |
| `pnpm ui:add <component>` | Add a shadcn/ui component into `packages/ui` (`pnpm --filter @guruvaani/ui ui:add`)  |
| `pnpm api:types`          | (If configured) Generate TypeScript types from FastAPI's `/openapi.json`             |

### Agent Execution Rules for `pnpm`

1. Install app-specific dependencies with `pnpm --filter @guruvaani/web add <pkg>`.
2. Install shared UI dependencies (Radix, Lucide, CVA, etc.) with `pnpm --filter @guruvaani/ui add <pkg>`.
3. Reference internal workspace packages using `"workspace:*"` (e.g., `"@guruvaani/ui": "workspace:*"`).
4. Never bypass root scripts with hardcoded absolute paths.

---

## 5. `packages/ui` (shadcn/ui) Implementation Rules

1. **Adding Components:** Always add shadcn components inside `packages/ui`:
   ```bash
   pnpm --filter @guruvaani/ui dlx shadcn@latest add button card badge input progress dialog
   ```
   (or via root `pnpm ui:add <component>`).
2. **Clean Exports:** Expose components via explicit `package.json` `exports` fields (e.g., `"./components/*": "./src/components/*.tsx"`, `"./lib/utils": "./src/lib/utils.ts"`, `"./styles/globals.css": "./src/styles/globals.css"`).
3. **Tailwind CSS Scanning:** Ensure `apps/web` imports `@guruvaani/ui/styles/globals.css` and configures Tailwind to scan `packages/ui/src/**/*.{ts,tsx}` (using `@source "../../../packages/ui/src";` in Tailwind v4 or `content` paths in Tailwind v3) so utility classes inside `packages/ui` are never purged.
4. **Next.js Transpilation:** `apps/web/next.config.ts` MUST declare `transpilePackages: ["@guruvaani/ui"]`.
5. **Component Boundaries:**
   - `packages/ui`: Reusable, domain-agnostic UI primitives and theme tokens only. Zero API calls, zero GuruVaani business logic.
   - `apps/web/src/components`: Domain/feature components composed from `@guruvaani/ui` primitives.
6. **Design System Source of Truth ("GuruVaani Archival Sanctuary"):**
   - Authoritative design guide: `E:\Projects\stitch_guruvaani_spiritual_audio_archive\guruvaani_design_system.md` (Warm Editorial Sanctuary: Deep Terracotta `#6E2517` primary, Warm Ochre `#7A5828` secondary archival metadata, Forest Sage `#2F4234` tertiary grounded cues, warm parchment surface scale `#FFF8F3`–`#ECE1D3` / dark `#17130B`–`#3A342B`).
   - All color, surface, typography, radius, and semantic pipeline tokens (`state-pending`, `state-active`, `state-ready`, `state-success`, `state-failed`, `state-aborted`) MUST be defined as CSS custom properties and Tailwind v4 `@theme inline` tokens in `packages/ui/src/styles/globals.css`.
   - **Tailwind CSS Only:** All styling across `packages/ui` and `apps/web` MUST use Tailwind CSS semantic utility classes (e.g., `bg-surface-container-low`, `border-outline-variant`, `text-state-success`, `bg-state-ready-container`). Do NOT hardcode raw hex values or arbitrary palette utilities (such as `emerald-*`, `sky-*`, `amber-*`, `violet-*`, `red-*`, `black/*`, `white`) in feature or UI components.
   - **Typography:** Load `Crimson Pro` (+ `Noto Serif Devanagari`), `PT Sans` (+ `Noto Sans Devanagari`), and `Spline Sans Mono` via `next/font/google` in `apps/web/src/app/layout.tsx`, using `tabular-nums` for timestamps, durations, sizes, and checksums and generous line-height (`1.6`–`1.65`) for Devanagari clarity.
   - **Accessibility & Status Badges:** Never communicate pipeline status by color alone — always pair `state-*` semantic tokens with a leading Lucide icon and explicit status label. Do NOT display raw backend `"IDK"` strings in the UI. Do NOT copy raw hardcoded placeholder strings from exported HTML files.

---

## 6. Frontend Engineering Standards (`apps/web`)

- **Framework:** Next.js App Router, React, TypeScript (`"strict": true`; avoid `any`).
- **Server vs. Client Components:** Default to React Server Components; add `"use client"` strictly to interactive leaves (file uploaders, polling tables, query inputs, forms).
- **API Client & Types:**
  - Treat FastAPI Pydantic schemas (`apps/api/app/schemas/`) and `/openapi.json` as the single source of truth for request/response contracts.
  - Centralize HTTP calls in `apps/web/src/lib/api/` using `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`).
  - Handle network failures, HTTP `409 Conflict`, and long-running requests with typed error handling and explicit UI states.

### Required Feature & API Contracts (Feature Parity Checklist)

Every screen in `apps/web` MUST implement these exact GuruVaani contracts:

#### A. Ask GuruVaani (`POST /api/v1/rag/query`)

- Submit user question and render up to **3 Grounded Source Cards**, displaying `summary`, `file`, `language`, and `start_sec`–`end_sec` formatted as `MM:SS` (or `HH:MM:SS` if ≥ 1 hour).
- When the backend returns `answer === "IDK"` or an empty `sources` array, render a clear **"No Grounded Answer Found"** empty state rather than an error banner or empty card list.

#### B. Discourse Library & Pipeline (`GET /api/v1/uploads`, `GET /api/v1/ingestion-jobs`, `POST /api/v1/uploads/{asset_id}/index`)

- Join ingestion jobs to audio assets using `(bucket_name, storage_path === object_key)`.
- Display accurate lifecycle badges using the 6 semantic `state-*` token pairs (icon + label):
  - Asset statuses: `uploading`, `uploaded`, `Ingested`, `INDEXING`, `INDEXED`, `FAILED`, `aborted`.
  - Job statuses: `PENDING`, `CLAIMED`, `DOWNLOADING`, `TRANSCRIBING`, `TRANSCRIBED`, `FAILED`.
- Show the **"Index for Search"** action button **only** when the linked job status is `TRANSCRIBED` AND the asset status is neither `INDEXING` nor `INDEXED`.
- Indexing is synchronous and can take time: show a clear pending/loading state, configure an extended client timeout, and gracefully handle HTTP `409` if indexing is already in progress.

#### C. Upload Discourse (`POST /api/v1/uploads/initiate`, S3 pre-signed PUTs, `POST /api/v1/uploads/{asset_id}/complete`, `POST /api/v1/uploads/{asset_id}/abort`)

- Restrict language selection strictly to worker-supported languages: **`hi`** (Hindi) and **`mr`** (Marathi).
- Support optional client-side SHA-256 checksum calculation.
- Support direct single-part PUT and **multipart uploads (>25 MB)** to Supabase S3 pre-signed URLs with real-time **part-by-part progress**.
- On upload cancellation or unrecoverable S3 part failure, invoke `POST /api/v1/uploads/{asset_id}/abort` so orphaned multipart uploads are cleaned up.

---

## 7. Backend & Infrastructure Invariants (`apps/api`)

- **CORS Configuration:** Ensure `apps/api/app/main.py` configures `CORSMiddleware` with allowed origins driven by environment variables (e.g., `CORS_ORIGINS`, defaulting to `http://localhost:3000` in local dev) so browser requests from Next.js succeed.
- **Database & Storage Schema:**
  - Tables: `audio_assets`, `ingestion_jobs`, `guruvaani_documents`.
  - Private S3 buckets: `guruvaani-audio`, `transcripts`.
- **Indexing Concurrency:** Preserve `SELECT ... FOR UPDATE SKIP LOCKED`, HTTP `409` conflict checks, deterministic `uuid5` chunk IDs, and prior vector deletion by `asset_id` inside `indexing.py`.
- **Python Environment:** Backend runs on **Python 3.12+** using a dedicated virtualenv (`apps/api/.venv` or root `venv`). Never mix Python tooling into `pnpm` dependencies; wrap Python execution via root `pnpm` scripts only.

---

## 8. Agent Workflow & Verification Checklist

When executing any task in this repository, follow this sequence:

1. **Inspect First:** Read relevant files in `apps/api/app/schemas/`, `apps/api/app/api/routes/`, `packages/ui/`, and `design/stitch/DESIGN.md` (if present) before editing.
2. **Plan Before Broad Refactors:** For multi-file migrations (e.g., moving `app/` → `apps/api/app/`), verify every path reference in tests, `.github/workflows/`, `docs/`, and `.env.example` before moving files.
3. **Keep Diffs Scoped:** Do not refactor unrelated backend services, SQL migrations, or Kaggle notebooks during frontend tasks.
4. **Mandatory Verification Before Completion:**
   - Run `pnpm typecheck` — must pass with 0 TypeScript errors.
   - Run `pnpm lint` — must pass with 0 lint errors.
   - Run `pnpm build` — must produce a clean Next.js production build resolving `@guruvaani/ui`.
   - Run `pnpm test:api` (or `pytest`) whenever any file under `apps/api/` is touched.
   - Confirm no `npm`/`yarn` lockfiles, `.env` secrets, or broken Streamlit imports were left behind.
