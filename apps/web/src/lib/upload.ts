import {
  abortUpload,
  completeUpload,
  initiateUpload,
} from "@/lib/api/guruvaani";
import type {
  AudioAssetResponse,
  CompletedPart,
  SupportedLanguage,
  UploadStrategy,
} from "@/types/api";

export type UploadPhase =
  | "hashing"
  | "initiating"
  | "uploading"
  | "completing"
  | "completed"
  | "cancelled"
  | "error";

export interface PartProgress {
  partNumber: number;
  loaded: number;
  total: number;
  status: "pending" | "uploading" | "done" | "error";
}

export interface UploadProgressState {
  phase: UploadPhase;
  strategy: UploadStrategy | null;
  loadedBytes: number;
  totalBytes: number;
  percent: number;
  currentPart: number | null;
  totalParts: number;
  partSizeBytes: number | null;
  checksum: string | null;
  etaSeconds: number | null;
  parts: PartProgress[];
  message: string;
}

export async function computeFileSha256(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  const bytes = new Uint8Array(digest);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function estimateEtaSeconds(
  loadedBytes: number,
  totalBytes: number,
  startedAtMs: number | null,
): number | null {
  if (!startedAtMs || loadedBytes <= 0 || loadedBytes >= totalBytes) {
    return null;
  }
  const elapsedSec = (Date.now() - startedAtMs) / 1000;
  if (elapsedSec < 0.5) return null;
  const bytesPerSec = loadedBytes / elapsedSec;
  if (bytesPerSec <= 0) return null;
  return Math.max(1, Math.round((totalBytes - loadedBytes) / bytesPerSec));
}

function putBlobWithProgress(
  url: string,
  body: Blob,
  contentType: string | null,
  onProgress: (loaded: number, total: number) => void,
  signal?: AbortSignal,
): Promise<{ etag: string | null }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url, true);
    xhr.timeout = 5 * 60 * 1000;

    if (contentType) {
      xhr.setRequestHeader("Content-Type", contentType);
    }

    const onAbort = () => {
      xhr.abort();
      reject(new DOMException("Upload cancelled.", "AbortError"));
    };

    if (signal) {
      if (signal.aborted) {
        reject(new DOMException("Upload cancelled.", "AbortError"));
        return;
      }
      signal.addEventListener("abort", onAbort, { once: true });
    }

    const cleanup = () => {
      signal?.removeEventListener("abort", onAbort);
    };

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(event.loaded, event.total);
      } else {
        onProgress(event.loaded, body.size);
      }
    };

    xhr.onload = () => {
      cleanup();
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve({ etag: xhr.getResponseHeader("ETag") });
      } else {
        const detail =
          xhr.responseText?.trim() || xhr.statusText || `HTTP ${xhr.status}`;
        reject(new Error(`Storage upload failed (${xhr.status}): ${detail}`));
      }
    };

    xhr.onerror = () => {
      cleanup();
      reject(
        new Error(
          "Storage upload failed due to a network or CORS error. Verify Supabase S3 CORS allows PUT from this origin and exposes the ETag header.",
        ),
      );
    };

    xhr.ontimeout = () => {
      cleanup();
      reject(new Error("Storage upload timed out."));
    };

    xhr.onabort = () => {
      cleanup();
      reject(new DOMException("Upload cancelled.", "AbortError"));
    };

    xhr.send(body);
  });
}

export interface UploadDiscourseOptions {
  file: File;
  language: SupportedLanguage;
  computeChecksum: boolean;
  signal?: AbortSignal;
  onProgress: (state: UploadProgressState) => void;
}

export async function uploadDiscourse({
  file,
  language,
  computeChecksum,
  signal,
  onProgress,
}: UploadDiscourseOptions): Promise<AudioAssetResponse> {
  const contentType = file.type || "application/octet-stream";
  const totalBytes = file.size;
  let checksum: string | null = null;
  let partSizeBytes: number | null = null;
  let uploadStartedAtMs: number | null = null;

  const emit = (
    partial: Partial<UploadProgressState> &
      Pick<UploadProgressState, "phase" | "message">,
  ) => {
    const loaded = partial.loadedBytes ?? 0;
    const total = partial.totalBytes ?? totalBytes;
    const percent =
      total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 0;
    onProgress({
      strategy: null,
      loadedBytes: loaded,
      totalBytes: total,
      percent,
      currentPart: null,
      totalParts: 0,
      partSizeBytes,
      checksum,
      etaSeconds:
        partial.phase === "uploading"
          ? estimateEtaSeconds(loaded, total, uploadStartedAtMs)
          : null,
      parts: [],
      ...partial,
    });
  };

  if (computeChecksum) {
    emit({
      phase: "hashing",
      message: "Computing SHA-256 checksum locally...",
    });
    if (signal?.aborted) {
      throw new DOMException("Upload cancelled.", "AbortError");
    }
    checksum = await computeFileSha256(file);
  }

  emit({
    phase: "initiating",
    message: "Preparing upload...",
  });

  const init = await initiateUpload(
    {
      filename: file.name,
      content_type: contentType,
      expected_size_bytes: totalBytes,
      checksum,
    },
    signal,
  );

  const assetId = init.asset_id;
  const uploadId = init.upload_id;
  const strategy = init.strategy;
  partSizeBytes = init.part_size_bytes;

  try {
    const completedParts: CompletedPart[] = [];
    uploadStartedAtMs = Date.now();

    if (strategy === "multipart") {
      if (!uploadId || !init.part_size_bytes || init.parts.length === 0) {
        throw new Error("Unable to initialize upload. Please try again.");
      }

      const partSize = init.part_size_bytes;
      const partStates: PartProgress[] = init.parts.map((part) => {
        const start = (part.part_number - 1) * partSize;
        const end = Math.min(start + partSize, totalBytes);
        return {
          partNumber: part.part_number,
          loaded: 0,
          total: Math.max(0, end - start),
          status: "pending",
        };
      });

      emit({
        phase: "uploading",
        strategy,
        loadedBytes: 0,
        totalBytes,
        currentPart: 1,
        totalParts: partStates.length,
        parts: [...partStates],
        message: "Uploading file...",
      });

      let committedBytes = 0;

      for (let i = 0; i < init.parts.length; i++) {
        const part = init.parts[i];
        const state = partStates[i];
        if (!part || !state) continue;

        const start = (part.part_number - 1) * partSize;
        const end = Math.min(start + partSize, totalBytes);
        const blob = file.slice(start, end);

        state.status = "uploading";
        emit({
          phase: "uploading",
          strategy,
          loadedBytes: committedBytes,
          totalBytes,
          currentPart: part.part_number,
          totalParts: partStates.length,
          parts: partStates.map((p) => ({ ...p })),
          message: "Uploading file...",
        });

        try {
          const result = await putBlobWithProgress(
            part.presigned_url,
            blob,
            null,
            (loaded) => {
              state.loaded = loaded;
              emit({
                phase: "uploading",
                strategy,
                loadedBytes: committedBytes + loaded,
                totalBytes,
                currentPart: part.part_number,
                totalParts: partStates.length,
                parts: partStates.map((p) => ({ ...p })),
                message: "Uploading file...",
              });
            },
            signal,
          );

          if (!result.etag) {
            throw new Error(
              "Upload verification failed. Ensure storage CORS exposes the ETag header.",
            );
          }

          state.loaded = blob.size;
          state.status = "done";
          committedBytes += blob.size;
          completedParts.push({
            part_number: part.part_number,
            etag: result.etag,
          });
        } catch (partError) {
          const isAbort =
            signal?.aborted ||
            (partError instanceof DOMException && partError.name === "AbortError");
          if (isAbort) {
            emit({
              phase: "cancelled",
              strategy,
              loadedBytes: committedBytes,
              totalBytes,
              currentPart: part.part_number,
              totalParts: partStates.length,
              parts: partStates.map((p) => ({ ...p })),
              message: "Upload aborted.",
            });
            throw partError;
          }

          state.status = "error";
          emit({
            phase: "error",
            strategy,
            loadedBytes: committedBytes,
            totalBytes,
            currentPart: part.part_number,
            totalParts: partStates.length,
            parts: partStates.map((p) => ({ ...p })),
            message:
              partError instanceof Error
                ? partError.message
                : "Upload failed. Please try again.",
          });
          throw partError;
        }
      }
    } else {
      if (!init.presigned_url) {
        throw new Error("Unable to initialize upload. Please try again.");
      }

      emit({
        phase: "uploading",
        strategy,
        loadedBytes: 0,
        totalBytes,
        totalParts: 1,
        currentPart: 1,
        message: "Uploading file...",
      });

      await putBlobWithProgress(
        init.presigned_url,
        file,
        contentType,
        (loaded, total) => {
          emit({
            phase: "uploading",
            strategy,
            loadedBytes: loaded,
            totalBytes: total,
            totalParts: 1,
            currentPart: 1,
            message: "Uploading file...",
          });
        },
        signal,
      );
    }

    emit({
      phase: "completing",
      strategy,
      loadedBytes: totalBytes,
      totalBytes,
      percent: 100,
      message: "Finalizing and verifying upload...",
    });

    const asset = await completeUpload(
      assetId,
      {
        upload_id: uploadId,
        parts: completedParts,
        checksum,
        language,
      },
      signal,
    );

    emit({
      phase: "completed",
      strategy,
      loadedBytes: totalBytes,
      totalBytes,
      percent: 100,
      message: "Upload verified and queued for transcription.",
    });

    return asset;
  } catch (error) {
    const isAbort =
      signal?.aborted ||
      (error instanceof DOMException && error.name === "AbortError");
    const reason = isAbort
      ? "Cancelled by user"
      : error instanceof Error
        ? error.message
        : "Upload failed";

    if (isAbort) {
      // Do not overwrite last transferred byte count or flash an error phase.
      try {
        await abortUpload(assetId, {
          upload_id: uploadId,
          reason,
        });
      } catch {
        // Best-effort cleanup; preserve abort state for display.
      }
      throw error;
    }

    try {
      await abortUpload(assetId, {
        upload_id: uploadId,
        reason,
      });
    } catch {
      // Best-effort cleanup; preserve original error for display.
    }

    throw error;
  }
}
