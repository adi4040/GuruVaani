CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS public.ingestion_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    file_name TEXT NOT NULL,
    bucket_name TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'hi',
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (
        status IN ('PENDING', 'CLAIMED', 'DOWNLOADING', 'TRANSCRIBING', 'TRANSCRIBED', 'FAILED')
    ),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_ingestion_jobs_bucket_path UNIQUE (bucket_name, storage_path)
);

CREATE INDEX IF NOT EXISTS ix_ingestion_jobs_status_created_at
    ON public.ingestion_jobs (status, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_ingestion_jobs_storage_path
    ON public.ingestion_jobs (storage_path);

CREATE OR REPLACE FUNCTION public.set_ingestion_jobs_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ingestion_jobs_updated_at ON public.ingestion_jobs;
CREATE TRIGGER trg_ingestion_jobs_updated_at
    BEFORE UPDATE ON public.ingestion_jobs
    FOR EACH ROW
    EXECUTE FUNCTION public.set_ingestion_jobs_updated_at();
