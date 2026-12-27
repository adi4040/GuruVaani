CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS public.audio_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    bucket_name TEXT NOT NULL,
    object_key TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    expected_size_bytes BIGINT NOT NULL CHECK (expected_size_bytes > 0),
    actual_size_bytes BIGINT CHECK (actual_size_bytes IS NULL OR actual_size_bytes >= 0),
    checksum TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'uploading', 'uploaded', 'failed', 'aborted', 'processing', 'indexed')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_audio_assets_bucket_key UNIQUE (bucket_name, object_key)
);

CREATE INDEX IF NOT EXISTS ix_audio_assets_status_created_at
    ON public.audio_assets (status, created_at DESC);

CREATE OR REPLACE FUNCTION public.set_audio_assets_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audio_assets_updated_at ON public.audio_assets;
CREATE TRIGGER trg_audio_assets_updated_at
    BEFORE UPDATE ON public.audio_assets
    FOR EACH ROW
    EXECUTE FUNCTION public.set_audio_assets_updated_at();
