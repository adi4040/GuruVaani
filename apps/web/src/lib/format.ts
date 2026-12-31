import type {
  AudioAssetResponse,
  IngestionJobResponse,
  LibraryEntry,
  SupportedLanguage,
} from "@/types/api";

export const SUPPORTED_LANGUAGES: ReadonlyArray<{
  value: SupportedLanguage;
  label: string;
  nativeLabel: string;
}> = [
  { value: "hi", label: "Hindi", nativeLabel: "हिन्दी" },
  { value: "mr", label: "Marathi", nativeLabel: "मराठी" },
];

export const ALLOWED_EXTENSIONS: ReadonlyArray<string> = [
  ".mp3",
  ".wav",
  ".m4a",
  ".ogg",
  ".flac",
  ".aac",
  ".mpeg",
  ".json",
  ".txt",
];

export const MULTIPART_THRESHOLD_BYTES = 25 * 1024 * 1024;
export const MAX_UPLOAD_SIZE_BYTES = 1024 * 1024 * 1024;

export function formatTimestamp(seconds: number): string {
  const totalSeconds = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const secs = totalSeconds % 60;

  if (hours >= 1) {
    return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function formatTimeRange(
  startSec: number | null,
  endSec: number | null,
): string {
  if (startSec === null && endSec === null) return "Timestamp unavailable";
  if (startSec === null) return `– ${formatTimestamp(endSec ?? 0)}`;
  if (endSec === null) return `${formatTimestamp(startSec)} –`;
  return `${formatTimestamp(startSec)} – ${formatTimestamp(endSec)}`;
}

export function formatDuration(
  startSec: number | null,
  endSec: number | null,
): string | null {
  if (startSec === null || endSec === null) return null;
  const duration = Math.max(0, endSec - startSec);
  if (duration < 60) {
    return `${duration.toFixed(1)}s`;
  }
  return formatTimestamp(duration);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(2)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function getLanguageLabel(code: string | null | undefined): string {
  if (!code) return "Unknown";
  const normalized = code.toLowerCase();
  if (normalized === "hi") return "Hindi · hi";
  if (normalized === "mr") return "Marathi · mr";
  return code;
}

export function makeLocationKey(bucketName: string, path: string): string {
  return `${bucketName}::${path}`;
}

export function joinJobsAndAssets(
  jobs: IngestionJobResponse[],
  assets: AudioAssetResponse[],
): LibraryEntry[] {
  const assetsByLocation = new Map<string, AudioAssetResponse>();
  for (const asset of assets) {
    assetsByLocation.set(makeLocationKey(asset.bucket_name, asset.object_key), asset);
  }
  return jobs.map((job) => ({
    job,
    asset: assetsByLocation.get(makeLocationKey(job.bucket_name, job.storage_path)) ?? null,
  }));
}

export function canIndexAsset(
  job: IngestionJobResponse,
  asset: AudioAssetResponse | null,
): boolean {
  if (!asset) return false;
  const jobStatus = job.status.toUpperCase();
  const assetStatus = asset.status.toUpperCase();
  return jobStatus === "TRANSCRIBED" && assetStatus !== "INDEXING" && assetStatus !== "INDEXED";
}

export function normalizeAssetDisplayStatus(status: string): string {
  const upper = status.toUpperCase();
  switch (upper) {
    case "INGESTED":
      return "Ingested";
    case "INDEXING":
    case "INDEXED":
    case "FAILED":
      return upper;
    case "UPLOADING":
    case "UPLOADED":
    case "PENDING":
    case "ABORTED":
    case "PROCESSING":
      return upper.toLowerCase();
    default:
      return status;
  }
}

export function getFileExtension(filename: string): string {
  const lastDot = filename.lastIndexOf(".");
  if (lastDot === -1) return "";
  return filename.slice(lastDot).toLowerCase();
}
