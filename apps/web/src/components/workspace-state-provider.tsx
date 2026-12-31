"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { ApiError } from "@/lib/api/client";
import {
  indexAudioAsset,
  listAudioAssets,
  listIngestionJobs,
  queryRag,
} from "@/lib/api/guruvaani";
import {
  ALLOWED_EXTENSIONS,
  formatBytes,
  getFileExtension,
  MAX_UPLOAD_SIZE_BYTES,
} from "@/lib/format";
import { uploadDiscourse, type UploadProgressState } from "@/lib/upload";
import type {
  AudioAssetResponse,
  IngestionJobResponse,
  RagQueryResponse,
  SupportedLanguage,
} from "@/types/api";

export type LibraryFeedbackState = {
  type: "success" | "warning" | "error";
  title: string;
  message: string;
};

type ArchiveStatus =
  | { state: "loading" }
  | { state: "ready"; indexedCount: number }
  | { state: "offline" };

interface AskState {
  question: string;
  isLoading: boolean;
  error: string | null;
  result: RagQueryResponse | null;
  setQuestion: (value: string) => void;
  submitQuestion: (rawQuestion: string) => Promise<void>;
}

interface LibraryState {
  jobs: IngestionJobResponse[];
  assets: AudioAssetResponse[];
  isLoading: boolean;
  isRefreshing: boolean;
  loadError: string | null;
  assetsWarning: string | null;
  statusFilter: string;
  searchQuery: string;
  expandedIds: Set<string>;
  indexingAssetIds: Set<string>;
  feedback: LibraryFeedbackState | null;
  setStatusFilter: (value: string) => void;
  setSearchQuery: (value: string) => void;
  toggleExpanded: (jobId: string) => void;
  refreshLibrary: (overrideStatus?: string) => Promise<void>;
  indexAsset: (fileName: string, assetId: string) => Promise<void>;
}

interface UploadState {
  selectedFile: File | null;
  validationError: string | null;
  language: SupportedLanguage;
  isUploading: boolean;
  progress: UploadProgressState | null;
  error: string | null;
  completedAsset: AudioAssetResponse | null;
  selectFile: (file: File | null) => void;
  setLanguage: (lang: SupportedLanguage) => void;
  startUpload: () => Promise<void>;
  abortActiveUpload: () => void;
  dismissTransfer: () => void;
}

interface WorkspaceContextValue {
  archiveStatus: ArchiveStatus;
  refreshArchiveStatus: () => Promise<void>;
  ask: AskState;
  library: LibraryState;
  upload: UploadState;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

function validateUploadFile(file: File): string | null {
  const ext = getFileExtension(file.name);
  if (!ALLOWED_EXTENSIONS.includes(ext)) {
    return `Unsupported file type "${ext || "unknown"}". Allowed types: ${ALLOWED_EXTENSIONS.join(", ")}`;
  }
  if (file.size <= 0) {
    return "The selected file is empty.";
  }
  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    return `File exceeds the maximum upload size of ${formatBytes(MAX_UPLOAD_SIZE_BYTES)}.`;
  }
  return null;
}

async function fetchIndexedCount(signal?: AbortSignal): Promise<ArchiveStatus> {
  try {
    const assets = await listAudioAssets({ limit: 200 }, signal);
    const indexedCount = assets.filter(
      (asset) => asset.status.toUpperCase() === "INDEXED",
    ).length;
    return { state: "ready", indexedCount };
  } catch {
    return { state: "offline" };
  }
}

async function fetchLibraryData(statusFilter: string, signal?: AbortSignal) {
  const [jobsResult, assetsResult] = await Promise.allSettled([
    listIngestionJobs({ status: statusFilter, limit: 100 }, signal),
    listAudioAssets({ limit: 200 }, signal),
  ]);

  let jobs: IngestionJobResponse[] = [];
  let loadError: string | null = null;
  if (jobsResult.status === "rejected") {
    const reason = jobsResult.reason;
    loadError =
      reason instanceof ApiError
        ? reason.detail
        : reason instanceof Error
          ? reason.message
          : "Failed to load ingestion jobs.";
  } else {
    jobs = jobsResult.value;
  }

  let assets: AudioAssetResponse[] = [];
  let assetsWarning: string | null = null;
  if (assetsResult.status === "rejected") {
    const reason = assetsResult.reason;
    assetsWarning =
      reason instanceof ApiError
        ? reason.detail
        : reason instanceof Error
          ? reason.message
          : "Asset indexing statuses are temporarily unavailable.";
  } else {
    assets = assetsResult.value;
  }

  return { jobs, assets, loadError, assetsWarning };
}

export function WorkspaceStateProvider({ children }: { children: ReactNode }) {
  // Archive status (top navbar)
  const [archiveStatus, setArchiveStatus] = useState<ArchiveStatus>({
    state: "loading",
  });

  // Ask GuruVaani state
  const [question, setQuestion] = useState("");
  const [askLoading, setAskLoading] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [askResult, setAskResult] = useState<RagQueryResponse | null>(null);

  // Discourse Library state
  const [jobs, setJobs] = useState<IngestionJobResponse[]>([]);
  const [assets, setAssets] = useState<AudioAssetResponse[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [libraryRefreshing, setLibraryRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [assetsWarning, setAssetsWarning] = useState<string | null>(null);
  const [statusFilter, setStatusFilterState] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [indexingAssetIds, setIndexingAssetIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [feedback, setFeedback] = useState<LibraryFeedbackState | null>(null);
  const libraryFetchSeqRef = useRef(0);

  // Upload Discourse state
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [language, setLanguage] = useState<SupportedLanguage>("hi");
  const [isUploading, setIsUploading] = useState(false);
  const [progress, setProgress] = useState<UploadProgressState | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [completedAsset, setCompletedAsset] =
    useState<AudioAssetResponse | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);

  const refreshArchiveStatus = useCallback(async () => {
    const next = await fetchIndexedCount();
    setArchiveStatus(next);
  }, []);

  const syncArchiveFromAssets = useCallback((assetList: AudioAssetResponse[]) => {
    const indexedCount = assetList.filter(
      (asset) => asset.status.toUpperCase() === "INDEXED",
    ).length;
    setArchiveStatus({ state: "ready", indexedCount });
  }, []);

  const refreshLibrary = useCallback(
    async () => {
      const seq = ++libraryFetchSeqRef.current;
      setLibraryRefreshing(true);
      setLoadError(null);
      setAssetsWarning(null);

      try {
        const data = await fetchLibraryData("All");
        if (seq !== libraryFetchSeqRef.current) return;
        setJobs(data.jobs);
        setAssets(data.assets);
        setLoadError(data.loadError);
        setAssetsWarning(data.assetsWarning);
        if (!data.assetsWarning) {
          syncArchiveFromAssets(data.assets);
        }
      } finally {
        if (seq === libraryFetchSeqRef.current) {
          setLibraryLoading(false);
          setLibraryRefreshing(false);
        }
      }
    },
    [syncArchiveFromAssets],
  );

  // Initial load of archive status & library once for the whole session
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const seq = ++libraryFetchSeqRef.current;

    void fetchLibraryData("All", controller.signal).then((data) => {
      if (!active || seq !== libraryFetchSeqRef.current) return;
      setJobs(data.jobs);
      setAssets(data.assets);
      setLoadError(data.loadError);
      setAssetsWarning(data.assetsWarning);
      setLibraryLoading(false);
      setLibraryRefreshing(false);

      if (data.assetsWarning) {
        setArchiveStatus({ state: "offline" });
      } else {
        const indexedCount = data.assets.filter(
          (asset) => asset.status.toUpperCase() === "INDEXED",
        ).length;
        setArchiveStatus({ state: "ready", indexedCount });
      }
    });

    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  const submitQuestion = useCallback(async (rawQuestion: string) => {
    const cleaned = rawQuestion.trim();
    if (!cleaned) return;

    setAskLoading(true);
    setAskError(null);
    setAskResult(null);

    try {
      const response = await queryRag({ question: cleaned });
      setAskResult(response);
    } catch (err) {
      if (err instanceof ApiError) {
        setAskError(err.detail);
      } else if (err instanceof Error) {
        setAskError(err.message);
      } else {
        setAskError("An unexpected error occurred while querying GuruVaani.");
      }
    } finally {
      setAskLoading(false);
    }
  }, []);

  const setStatusFilter = useCallback((value: string) => {
    setStatusFilterState(value);
  }, []);

  const toggleExpanded = useCallback((jobId: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(jobId)) {
        next.delete(jobId);
      } else {
        next.add(jobId);
      }
      return next;
    });
  }, []);

  const indexAsset = useCallback(
    async (fileName: string, assetId: string) => {
      setFeedback(null);
      setIndexingAssetIds((prev) => {
        const next = new Set(prev);
        next.add(assetId);
        return next;
      });

      try {
        const updated = await indexAudioAsset(assetId);
        setAssets((prev) => {
          const next = prev.map((item) =>
            item.id === updated.id ? updated : item,
          );
          syncArchiveFromAssets(next);
          return next;
        });
        setFeedback({
          type: "success",
          title: "Indexing complete",
          message: `"${fileName}" is now marked ${updated.status} and ready for Ask GuruVaani.`,
        });
      } catch (err) {
        if (err instanceof ApiError && err.isConflict) {
          setFeedback({
            type: "warning",
            title: "Indexing already in progress",
            message: `"${fileName}" is already being indexed by another request. Refreshing status now.`,
          });
        } else {
          const message =
            err instanceof ApiError
              ? err.detail
              : err instanceof Error
                ? err.message
                : "Indexing failed unexpectedly.";
          setFeedback({
            type: "error",
            title: "Indexing failed",
            message: `"${fileName}": ${message}`,
          });
        }
        await refreshLibrary();
      } finally {
        setIndexingAssetIds((prev) => {
          const next = new Set(prev);
          next.delete(assetId);
          return next;
        });
      }
    },
    [refreshLibrary, syncArchiveFromAssets],
  );

  const selectFile = useCallback((file: File | null) => {
    setUploadError(null);
    setCompletedAsset(null);
    setProgress(null);
    if (!file) {
      setSelectedFile(null);
      setValidationError(null);
      return;
    }
    const problem = validateUploadFile(file);
    if (problem) {
      setSelectedFile(null);
      setValidationError(problem);
      return;
    }
    setValidationError(null);
    setSelectedFile(file);
  }, []);

  const startUpload = useCallback(async () => {
    if (!selectedFile || isUploading) return;

    const controller = new AbortController();
    uploadAbortRef.current = controller;

    setIsUploading(true);
    setUploadError(null);
    setCompletedAsset(null);
    setProgress(null);

    try {
      const asset = await uploadDiscourse({
        file: selectedFile,
        language,
        computeChecksum: false,
        signal: controller.signal,
        onProgress: (state) => {
          if (controller.signal.aborted) {
            return;
          }
          setProgress(state);
        },
      });
      setCompletedAsset(asset);
      void refreshLibrary();
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof DOMException && err.name === "AbortError")
      ) {
        setProgress((prev) =>
          prev
            ? {
                ...prev,
                phase: "cancelled",
                etaSeconds: null,
                message: "Upload aborted.",
              }
            : null,
        );
        setUploadError("Upload was aborted.");
      } else {
        const message =
          err instanceof Error
            ? err.message
            : "Upload failed due to an unexpected error.";
        setProgress((prev) =>
          prev
            ? { ...prev, phase: "error", etaSeconds: null, message }
            : null,
        );
        setUploadError(message);
      }
    } finally {
      uploadAbortRef.current = null;
      setIsUploading(false);
    }
  }, [isUploading, language, refreshLibrary, selectedFile]);

  const abortActiveUpload = useCallback(() => {
    const controller = uploadAbortRef.current;
    if (!controller || controller.signal.aborted) return;
    controller.abort();
    setProgress((prev) =>
      prev
        ? {
            ...prev,
            phase: "cancelled",
            etaSeconds: null,
            message: "Upload aborted.",
          }
        : null,
    );
    setUploadError("Upload was aborted.");
  }, []);

  const dismissTransfer = useCallback(() => {
    if (isUploading) return;
    setProgress(null);
    setUploadError(null);
    setCompletedAsset(null);
  }, [isUploading]);

  const value: WorkspaceContextValue = {
    archiveStatus,
    refreshArchiveStatus,
    ask: {
      question,
      isLoading: askLoading,
      error: askError,
      result: askResult,
      setQuestion,
      submitQuestion,
    },
    library: {
      jobs,
      assets,
      isLoading: libraryLoading,
      isRefreshing: libraryRefreshing,
      loadError,
      assetsWarning,
      statusFilter,
      searchQuery,
      expandedIds,
      indexingAssetIds,
      feedback,
      setStatusFilter,
      setSearchQuery,
      toggleExpanded,
      refreshLibrary,
      indexAsset,
    },
    upload: {
      selectedFile,
      validationError,
      language,
      isUploading,
      progress,
      error: uploadError,
      completedAsset,
      selectFile,
      setLanguage,
      startUpload,
      abortActiveUpload,
      dismissTransfer,
    },
  };

  return (
    <WorkspaceContext.Provider value={value}>
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspaceState(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error(
      "useWorkspaceState must be used within WorkspaceStateProvider.",
    );
  }
  return ctx;
}
