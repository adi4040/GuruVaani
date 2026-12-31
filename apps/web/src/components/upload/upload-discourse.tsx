"use client";

import { Progress } from "@guruvaani/ui/components/progress";
import { cn } from "@guruvaani/ui/lib/utils";
import {
  AlertCircle,
  AudioWaveform,
  Ban,
  CheckCircle2,
  Circle,
  Clock,
  CloudUpload,
  FileAudio,
  FolderOpen,
  Library,
  RefreshCw,
  X,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";

import { useWorkspaceState } from "@/components/workspace-state-provider";
import {
  ALLOWED_EXTENSIONS,
  formatBytes,
  getLanguageLabel,
  SUPPORTED_LANGUAGES,
} from "@/lib/format";

const ACCEPT_ATTR = ALLOWED_EXTENSIONS.join(",");

function formatEta(seconds: number | null): string | null {
  if (seconds === null) return null;
  if (seconds < 60) return `~${seconds} sec remaining`;
  const minutes = Math.ceil(seconds / 60);
  return `~${minutes} min remaining`;
}

export function UploadDiscourse() {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const {
    upload: {
      selectedFile,
      validationError,
      language,
      isUploading,
      progress,
      error,
      completedAsset,
      selectFile,
      setLanguage,
      startUpload,
      abortActiveUpload,
      dismissTransfer,
    },
  } = useWorkspaceState();

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0] ?? null;
    selectFile(file);
    event.target.value = "";
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (isUploading) return;
    const file = event.dataTransfer.files?.[0] ?? null;
    selectFile(file);
  }

  const activeFile = selectedFile;
  const showTransferCard =
    isUploading ||
    progress !== null ||
    completedAsset !== null ||
    error !== null;

  const transferPhase = completedAsset
    ? "completed"
    : progress?.phase ?? "idle";

  const displayPercent = completedAsset ? 100 : progress?.percent ?? 0;
  const displayLoaded = completedAsset
    ? completedAsset.actual_size_bytes ?? completedAsset.expected_size_bytes
    : progress?.loadedBytes ?? 0;
  const displayTotal = completedAsset
    ? completedAsset.expected_size_bytes
    : progress?.totalBytes ?? activeFile?.size ?? 0;
  const displayFilename =
    completedAsset?.original_filename ?? activeFile?.name ?? null;

  const etaLabel =
    transferPhase === "uploading" ? formatEta(progress?.etaSeconds ?? null) : null;

  const transferSubtitle = (() => {
    switch (transferPhase) {
      case "initiating":
        return "Preparing transfer";
      case "uploading":
        return "Upload in progress";
      case "completing":
        return "Verifying uploaded file";
      case "completed":
        return "Transfer verified and queued";
      case "cancelled":
        return "Transfer aborted by user";
      case "error":
        return "Transfer failed";
      case "idle":
      default:
        return activeFile ? "Ready to upload" : "Waiting for file selection";
    }
  })();

  const transferBadge = (() => {
    switch (transferPhase) {
      case "initiating":
      case "uploading":
      case "completing":
        return {
          label: "uploading",
          className:
            "bg-state-active-container text-on-state-active-container",
          icon: <RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />,
        };
      case "completed":
        return {
          label: "uploaded",
          className:
            "bg-state-success-container text-on-state-success-container",
          icon: <CheckCircle2 className="size-3.5" aria-hidden="true" />,
        };
      case "cancelled":
        return {
          label: "aborted",
          className:
            "bg-state-aborted-container text-on-state-aborted-container",
          icon: <Ban className="size-3.5" aria-hidden="true" />,
        };
      case "error":
        return {
          label: "FAILED",
          className:
            "bg-state-failed-container text-on-state-failed-container",
          icon: <AlertCircle className="size-3.5" aria-hidden="true" />,
        };
      case "idle":
      default:
        return {
          label: "pending",
          className:
            "bg-state-pending-container text-on-state-pending-container",
          icon: <Clock className="size-3.5" aria-hidden="true" />,
        };
    }
  })();

  const progressIndicatorClass = cn(
    "h-2 bg-surface-container-highest",
    transferPhase === "completed" &&
      "[&>[data-slot=progress-indicator]]:bg-state-success",
    transferPhase === "error" &&
      "[&>[data-slot=progress-indicator]]:bg-state-failed",
    transferPhase === "cancelled" &&
      "[&>[data-slot=progress-indicator]]:bg-state-aborted",
    (transferPhase === "initiating" ||
      transferPhase === "uploading" ||
      transferPhase === "completing" ||
      transferPhase === "idle") &&
      "[&>[data-slot=progress-indicator]]:bg-state-active",
  );

  return (
    <section
      aria-label="Upload discourse workspace"
      className={cn(
        "mx-auto grid w-full grid-cols-1 items-stretch transition-[max-width,grid-template-columns,gap] duration-500 ease-archival-enter",
        showTransferCard
          ? "max-w-5xl gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]"
          : "max-w-[520px] gap-0 lg:grid-cols-[minmax(0,1fr)_0fr]",
      )}
    >
      {/* Left Card: New Discourse (centered by default, glides left on upload start) */}
      <article className="flex min-w-0 flex-col justify-between gap-6 rounded-md border border-outline-variant bg-surface-container-lowest p-6">
        <div className="flex flex-col gap-6">
          <header className="flex items-center justify-between gap-2 border-b border-outline-variant pb-2">
            <div>
              <h2 className="font-serif text-[24px] leading-[32px] font-semibold text-on-surface">
                New Discourse
              </h2>
              <p className="text-[13px] leading-[20px] text-on-surface-variant">
                Ready-to-upload state
              </p>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full bg-state-pending-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-state-pending-container">
              <Clock className="size-3.5" aria-hidden="true" />
              <span>Ready</span>
            </span>
          </header>

          {/* Drag-and-Drop Audio Box */}
          <div
            onDragOver={(event) => {
              event.preventDefault();
              if (!isUploading) setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={handleDrop}
            className={cn(
              "flex flex-col items-center gap-4 rounded-md border-2 border-dashed bg-surface-container-low p-8 text-center transition-colors duration-120 ease-out",
              isDragging
                ? "border-primary bg-surface-variant/40"
                : "border-outline hover:border-primary",
              isUploading && "pointer-events-none opacity-65",
            )}
          >
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT_ATTR}
              onChange={handleFileChange}
              className="hidden"
              disabled={isUploading}
            />
            <div className="flex size-12 items-center justify-center rounded-full bg-surface-container text-primary">
              <FileAudio className="size-6" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-1">
              <p className="break-all text-[16px] leading-[24px] font-bold text-on-surface">
                {activeFile
                  ? activeFile.name
                  : "Drag and drop discourse audio here"}
              </p>
              <p className="text-[13px] leading-[20px] text-on-surface-variant">
                {activeFile
                  ? formatBytes(activeFile.size)
                  : "Supports .mp3, .wav, .m4a (plus .ogg, .flac, .aac) · Max 1 GB"}
              </p>
            </div>
            <button
              type="button"
              disabled={isUploading}
              onClick={() => inputRef.current?.click()}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded border border-outline-variant bg-surface-container-lowest px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface transition-colors duration-120 ease-out hover:bg-surface-container disabled:opacity-50"
            >
              <FolderOpen className="size-4" aria-hidden="true" />
              <span>
                {activeFile ? "Change Audio File" : "Browse Audio File"}
              </span>
            </button>
          </div>

          {validationError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded border border-state-failed/30 bg-state-failed-container px-3 py-2 text-[13px] text-on-state-failed-container"
            >
              <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <span>{validationError}</span>
            </div>
          )}

          {/* Language Selector (Radio Card Buttons) */}
          <div className="flex flex-col gap-2">
            <span className="text-[14px] leading-[20px] font-bold tracking-[0.1px] text-on-surface">
              Transcription Language
            </span>
            <div
              className="grid grid-cols-1 gap-2 sm:grid-cols-2"
              role="radiogroup"
              aria-label="Transcription language"
            >
              {SUPPORTED_LANGUAGES.map((lang) => {
                const selected = language === lang.value;
                return (
                  <button
                    key={lang.value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    disabled={isUploading}
                    onClick={() => setLanguage(lang.value)}
                    className={cn(
                      "flex min-h-10 items-center justify-between gap-2 rounded border px-4 py-2 text-[14px] leading-[20px] font-bold tracking-[0.1px] transition-colors duration-120 ease-out disabled:opacity-60",
                      selected
                        ? "border-primary bg-surface-variant text-primary"
                        : "border-outline-variant bg-surface-container-low text-on-surface hover:bg-surface-container",
                    )}
                  >
                    <span className="truncate">
                      {lang.label} ({lang.value}) · {lang.nativeLabel}
                    </span>
                    {selected ? (
                      <CheckCircle2 className="size-[18px] shrink-0" aria-hidden="true" />
                    ) : (
                      <Circle
                        className="size-[18px] shrink-0 text-on-surface-variant"
                        aria-hidden="true"
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <footer className="flex items-center justify-between gap-4 border-t border-outline-variant pt-4">
          <span className="text-[13px] leading-[20px] text-on-surface-variant">
            Max file size: 1 GB
          </span>
          <button
            type="button"
            disabled={!activeFile || isUploading}
            onClick={() => void startUpload()}
            className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded bg-primary px-8 py-2 text-[14px] leading-[20px] font-bold tracking-[0.1px] text-primary-foreground transition-colors duration-120 ease-out hover:bg-primary-container disabled:pointer-events-none disabled:opacity-50"
          >
            {isUploading ? (
              <RefreshCw className="size-[18px] animate-spin" aria-hidden="true" />
            ) : (
              <CloudUpload className="size-[18px]" aria-hidden="true" />
            )}
            <span>{isUploading ? "Uploading…" : "Start Upload"}</span>
          </button>
        </footer>
      </article>

      {/* Right Card: Active Transfer (slides in smoothly when upload starts) */}
      <div
        aria-hidden={!showTransferCard}
        inert={!showTransferCard}
        className={cn(
          "min-w-0 overflow-hidden transition-[opacity,transform] duration-500 ease-archival-enter",
          showTransferCard
            ? "grid translate-x-0 opacity-100"
            : "hidden translate-x-6 opacity-0 lg:grid lg:pointer-events-none",
        )}
      >
        <article className="flex h-full min-w-0 flex-col justify-between gap-6 rounded-md border border-outline-variant bg-surface-container-lowest p-6 lg:min-w-[440px]">
          <div className="flex flex-col gap-6">
            <header className="flex items-center justify-between gap-2 border-b border-outline-variant pb-2">
              <div>
                <h2 className="font-serif text-[24px] leading-[32px] font-semibold text-on-surface">
                  Active Transfer
                </h2>
                <p className="text-[13px] leading-[20px] text-on-surface-variant">
                  {transferSubtitle}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span
                  className={cn(
                    "inline-flex items-center gap-1 rounded-full px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px]",
                    transferBadge.className,
                  )}
                >
                  {transferBadge.icon}
                  <span>{transferBadge.label}</span>
                </span>
                {transferPhase === "cancelled" && (
                  <button
                    type="button"
                    onClick={dismissTransfer}
                    aria-label="Close active transfer card"
                    title="Dismiss"
                    className="inline-flex size-8 items-center justify-center rounded-full border border-outline-variant bg-surface-container-low text-on-surface-variant transition-colors duration-120 ease-out hover:border-outline hover:bg-surface-container hover:text-on-surface"
                  >
                    <X className="size-4" aria-hidden="true" />
                  </button>
                )}
              </div>
            </header>

            {/* File Identity & Metadata */}
            <div className="flex flex-col gap-2 rounded border border-outline-variant bg-surface-container-low p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex min-w-0 items-center gap-2 text-on-surface">
                  <AudioWaveform
                    className="size-5 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <span
                    className={cn(
                      "truncate font-mono text-[13px] leading-[18px] font-medium",
                      !displayFilename && "text-on-surface-variant",
                    )}
                    title={displayFilename ?? undefined}
                  >
                    {displayFilename ?? "No discourse file selected"}
                  </span>
                </div>
                <span className="shrink-0 rounded-full border border-outline-variant bg-surface-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
                  {getLanguageLabel(language)}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-4 font-mono text-[12px] leading-[16px] tracking-[0.2px] text-on-surface-variant tabular-nums">
                <span>
                  Total size:{" "}
                  {displayTotal > 0 ? formatBytes(displayTotal) : "—"}
                </span>
              </div>
            </div>

            {/* Overall Transfer Progress Bar */}
            <div className="flex flex-col gap-2">
              <div className="flex items-baseline justify-between gap-4">
                <span className="text-[16px] leading-[24px] font-bold text-on-surface tabular-nums">
                  {displayPercent}% uploaded
                </span>
                <span
                  className={cn(
                    "font-mono text-[13px] leading-[18px] font-medium tabular-nums",
                    transferPhase === "completed"
                      ? "text-state-success"
                      : transferPhase === "error"
                        ? "text-state-failed"
                        : transferPhase === "cancelled"
                          ? "text-state-aborted"
                          : "text-state-active",
                  )}
                >
                  {transferPhase === "completed"
                    ? "Verified"
                    : transferPhase === "initiating"
                      ? "Preparing"
                      : transferPhase === "completing"
                        ? "Finalizing"
                        : transferPhase === "uploading"
                          ? "Uploading"
                          : transferPhase === "cancelled"
                            ? "Aborted"
                            : transferPhase === "error"
                              ? "Failed"
                              : "Idle"}
                </span>
              </div>

              <Progress
                value={displayPercent}
                aria-label="Upload progress"
                className={progressIndicatorClass}
              />

              <div className="flex items-center justify-between gap-2 font-mono text-[12px] leading-[16px] tracking-[0.2px] text-on-surface-variant tabular-nums">
                <span>
                  {formatBytes(displayLoaded)} / {formatBytes(displayTotal)}
                </span>
                <span>
                  {etaLabel ??
                    (transferPhase === "completed"
                      ? "Queued as PENDING"
                      : progress?.message ?? "Ready when you are")}
                </span>
              </div>
            </div>

            {/* Error / Abort Feedback */}
            {error && (
              <div
                role="alert"
                className={cn(
                  "flex items-start gap-2 rounded border px-4 py-3 text-[13px] leading-[20px]",
                  transferPhase === "cancelled"
                    ? "border-state-aborted/30 bg-state-aborted-container text-on-state-aborted-container"
                    : "border-state-failed/30 bg-state-failed-container text-on-state-failed-container",
                )}
              >
                {transferPhase === "cancelled" ? (
                  <Ban className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                ) : (
                  <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                )}
                <span>{error}</span>
              </div>
            )}

            {/* Completed Asset Verification Info */}
            {completedAsset && (
              <div className="flex flex-col gap-2 rounded border border-state-success/30 bg-state-success-container p-4 text-on-state-success-container">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-[12px] font-bold">
                    <CheckCircle2 className="size-4" aria-hidden="true" />
                    <span>Queued for Transcription</span>
                  </span>
                  <Link
                    href="/library"
                    className="inline-flex items-center gap-1 rounded-full border border-state-success/40 bg-surface-container-lowest px-3 py-1 text-[12px] font-bold text-on-surface transition-colors duration-120 ease-out hover:bg-surface-container"
                  >
                    <Library className="size-3.5" aria-hidden="true" />
                    <span>Open Library</span>
                  </Link>
                </div>
                <p className="break-all font-mono text-[11px] opacity-90">
                  Asset ID: {completedAsset.id} · Key: {completedAsset.object_key}
                </p>
              </div>
            )}
          </div>

          <footer className="flex items-center justify-between gap-4 border-t border-outline-variant pt-4">
            <span className="text-[13px] leading-[20px] text-on-surface-variant">
              Auto-queues for transcription on completion
            </span>
            <button
              type="button"
              disabled={!isUploading}
              onClick={abortActiveUpload}
              className="inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1 rounded border border-outline-variant bg-surface-container-lowest px-4 py-1 text-[14px] leading-[20px] font-bold tracking-[0.1px] text-state-failed transition-colors duration-120 ease-out hover:bg-state-failed-container disabled:pointer-events-none disabled:opacity-45"
            >
              <XCircle className="size-[18px]" aria-hidden="true" />
              <span>Abort Upload</span>
            </button>
          </footer>
        </article>
      </div>
    </section>
  );
}
