ALTER TABLE public.audio_assets
    DROP CONSTRAINT IF EXISTS audio_assets_status_check;

ALTER TABLE public.audio_assets
    ADD CONSTRAINT audio_assets_status_check CHECK (
        lower(status) = ANY (
            ARRAY[
                'pending'::text,
                'uploading'::text,
                'uploaded'::text,
                'ingested'::text,
                'processing'::text,
                'indexing'::text,
                'indexed'::text,
                'failed'::text,
                'aborted'::text
            ]
        )
    );
