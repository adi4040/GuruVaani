ALTER TABLE public.guruvaani_documents
    ADD COLUMN IF NOT EXISTS asset_id UUID,
    ADD COLUMN IF NOT EXISTS chunk_index INTEGER;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_guruvaani_documents_asset_id'
          AND conrelid = 'public.guruvaani_documents'::regclass
    ) THEN
        ALTER TABLE public.guruvaani_documents
            ADD CONSTRAINT fk_guruvaani_documents_asset_id
            FOREIGN KEY (asset_id) REFERENCES public.audio_assets(id) ON DELETE CASCADE;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_guruvaani_documents_chunk_index'
          AND conrelid = 'public.guruvaani_documents'::regclass
    ) THEN
        ALTER TABLE public.guruvaani_documents
            ADD CONSTRAINT chk_guruvaani_documents_chunk_index
            CHECK (chunk_index IS NULL OR chunk_index >= 0);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_guruvaani_documents_asset_id
    ON public.guruvaani_documents (asset_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_guruvaani_documents_asset_chunk
    ON public.guruvaani_documents (asset_id, chunk_index)
    WHERE asset_id IS NOT NULL AND chunk_index IS NOT NULL;
