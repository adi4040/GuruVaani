-- Run this if public.ingestion_jobs was already created before bucket_name and language were added.
ALTER TABLE public.ingestion_jobs
    ADD COLUMN IF NOT EXISTS bucket_name TEXT,
    ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'hi';

-- Backfill bucket_name / storage_path if old rows stored "<bucket>/<object_key>" in storage_path
UPDATE public.ingestion_jobs
SET
    bucket_name = split_part(storage_path, '/', 1),
    storage_path = substring(storage_path from position('/' in storage_path) + 1)
WHERE bucket_name IS NULL AND position('/' in storage_path) > 0;

ALTER TABLE public.ingestion_jobs
    ALTER COLUMN bucket_name SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_ingestion_jobs_bucket_path'
    ) THEN
        ALTER TABLE public.ingestion_jobs
            ADD CONSTRAINT uq_ingestion_jobs_bucket_path UNIQUE (bucket_name, storage_path);
    END IF;
END $$;
