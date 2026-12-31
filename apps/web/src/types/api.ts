export type SupportedLanguage = "hi" | "mr";

export type UploadStrategy = "direct" | "multipart";

export type AssetStatus =
  | "pending"
  | "uploading"
  | "uploaded"
  | "Ingested"
  | "INGESTED"
  | "processing"
  | "INDEXING"
  | "INDEXED"
  | "FAILED"
  | "failed"
  | "aborted"
  | (string & {});

export type IngestionJobStatus =
  | "PENDING"
  | "CLAIMED"
  | "DOWNLOADING"
  | "TRANSCRIBING"
  | "TRANSCRIBED"
  | "FAILED"
  | (string & {});

export interface HealthResponse {
  status: string;
}

export interface UploadInitiateRequest {
  filename: string;
  content_type: string;
  expected_size_bytes: number;
  checksum?: string | null;
}

export interface UploadPartURL {
  part_number: number;
  presigned_url: string;
}

export interface UploadInitiateResponse {
  asset_id: string;
  bucket_name: string;
  object_key: string;
  strategy: UploadStrategy;
  presigned_url: string | null;
  upload_id: string | null;
  part_size_bytes: number | null;
  parts: UploadPartURL[];
}

export interface CompletedPart {
  part_number: number;
  etag: string;
}

export interface UploadCompleteRequest {
  upload_id?: string | null;
  parts?: CompletedPart[];
  checksum?: string | null;
  language: SupportedLanguage;
}

export interface UploadAbortRequest {
  upload_id?: string | null;
  reason?: string | null;
}

export interface AudioAssetResponse {
  id: string;
  bucket_name: string;
  object_key: string;
  original_filename: string;
  content_type: string;
  expected_size_bytes: number;
  actual_size_bytes: number | null;
  checksum: string | null;
  status: AssetStatus;
  created_at: string;
  updated_at: string;
}

export interface IngestionJobResponse {
  id: string;
  file_name: string;
  bucket_name: string;
  storage_path: string;
  language: string;
  status: IngestionJobStatus;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface RagQueryRequest {
  question: string;
}

export interface RagSourceCitation {
  doc_id: number;
  summary: string;
  file: string | null;
  language: string | null;
  start_sec: number | null;
  end_sec: number | null;
}

export interface RagQueryResponse {
  answer: string | null;
  sources: RagSourceCitation[];
}

export interface LibraryEntry {
  job: IngestionJobResponse;
  asset: AudioAssetResponse | null;
}
