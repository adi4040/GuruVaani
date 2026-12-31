import { apiRequest } from "@/lib/api/client";
import type {
  AudioAssetResponse,
  HealthResponse,
  IngestionJobResponse,
  RagQueryRequest,
  RagQueryResponse,
  UploadAbortRequest,
  UploadCompleteRequest,
  UploadInitiateRequest,
  UploadInitiateResponse,
} from "@/types/api";

export const INDEXING_TIMEOUT_MS = 10 * 60 * 1000;
export const RAG_TIMEOUT_MS = 2 * 60 * 1000;

export function checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health", {
    method: "GET",
    timeoutMs: 8_000,
    signal,
  });
}

export function listAudioAssets(
  params: { status?: string; limit?: number } = {},
  signal?: AbortSignal,
): Promise<AudioAssetResponse[]> {
  const search = new URLSearchParams();
  search.set("limit", String(params.limit ?? 200));
  if (params.status && params.status !== "All") {
    search.set("status", params.status);
  }
  return apiRequest<AudioAssetResponse[]>(`/api/v1/uploads?${search.toString()}`, {
    method: "GET",
    timeoutMs: 15_000,
    signal,
  });
}

export function listIngestionJobs(
  params: { status?: string; limit?: number } = {},
  signal?: AbortSignal,
): Promise<IngestionJobResponse[]> {
  const search = new URLSearchParams();
  search.set("limit", String(params.limit ?? 100));
  if (params.status && params.status !== "All") {
    search.set("status", params.status);
  }
  return apiRequest<IngestionJobResponse[]>(
    `/api/v1/ingestion-jobs?${search.toString()}`,
    {
      method: "GET",
      timeoutMs: 15_000,
      signal,
    },
  );
}

export function initiateUpload(
  payload: UploadInitiateRequest,
  signal?: AbortSignal,
): Promise<UploadInitiateResponse> {
  return apiRequest<UploadInitiateResponse>("/api/v1/uploads/initiate", {
    method: "POST",
    body: payload,
    timeoutMs: 30_000,
    signal,
  });
}

export function completeUpload(
  assetId: string,
  payload: UploadCompleteRequest,
  signal?: AbortSignal,
): Promise<AudioAssetResponse> {
  return apiRequest<AudioAssetResponse>(`/api/v1/uploads/${assetId}/complete`, {
    method: "POST",
    body: payload,
    timeoutMs: 60_000,
    signal,
  });
}

export function abortUpload(
  assetId: string,
  payload: UploadAbortRequest,
): Promise<AudioAssetResponse> {
  return apiRequest<AudioAssetResponse>(`/api/v1/uploads/${assetId}/abort`, {
    method: "POST",
    body: payload,
    timeoutMs: 15_000,
  });
}

export function indexAudioAsset(
  assetId: string,
  signal?: AbortSignal,
): Promise<AudioAssetResponse> {
  return apiRequest<AudioAssetResponse>(`/api/v1/uploads/${assetId}/index`, {
    method: "POST",
    timeoutMs: INDEXING_TIMEOUT_MS,
    signal,
  });
}

export function queryRag(
  payload: RagQueryRequest,
  signal?: AbortSignal,
): Promise<RagQueryResponse> {
  return apiRequest<RagQueryResponse>("/api/v1/rag/query", {
    method: "POST",
    body: payload,
    timeoutMs: RAG_TIMEOUT_MS,
    signal,
  });
}
