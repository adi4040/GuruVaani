"use client";

import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@guruvaani/ui/components/alert";
import { Skeleton } from "@guruvaani/ui/components/skeleton";
import { cn } from "@guruvaani/ui/lib/utils";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Library,
  RefreshCw,
  Search,
  Upload,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { Fragment, useMemo } from "react";

import { JobStatusBadge } from "@/components/status-badge";
import { useWorkspaceState } from "@/components/workspace-state-provider";
import {
  canIndexAsset,
  formatBytes,
  formatDateTime,
  getLanguageLabel,
  joinJobsAndAssets,
} from "@/lib/format";
import type { LibraryEntry } from "@/types/api";

type FilterKey = "all" | "ready" | "active" | "indexed" | "pending" | "failed";

function classifyEntry(
  entry: LibraryEntry,
  indexingAssetIds: Set<string>,
): Exclude<FilterKey, "all"> {
  const jobStatus = entry.job.status.toUpperCase();
  const assetStatus = (entry.asset?.status ?? "").toUpperCase();
  const isLocallyIndexing =
    entry.asset !== null && indexingAssetIds.has(entry.asset.id);

  if (
    isLocallyIndexing ||
    assetStatus === "INDEXING" ||
    jobStatus === "CLAIMED" ||
    jobStatus === "DOWNLOADING" ||
    jobStatus === "TRANSCRIBING"
  ) {
    return "active";
  }
  if (assetStatus === "INDEXED") {
    return "indexed";
  }
  if (jobStatus === "FAILED" || assetStatus === "FAILED") {
    return "failed";
  }
  if (canIndexAsset(entry.job, entry.asset)) {
    return "ready";
  }
  return "pending";
}

function getMetadataLine(entry: LibraryEntry): string {
  const segments: string[] = [];
  if (entry.asset?.actual_size_bytes != null) {
    segments.push(formatBytes(entry.asset.actual_size_bytes));
  }
  segments.push(formatDateTime(entry.job.updated_at));
  return segments.join(" · ");
}

export function DiscourseLibrary() {
  const {
    library: {
      jobs,
      assets,
      isLoading,
      isRefreshing,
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
  } = useWorkspaceState();

  const allEntries = useMemo(
    () => joinJobsAndAssets(jobs, assets),
    [jobs, assets],
  );

  const counts = useMemo(() => {
    const result = {
      all: allEntries.length,
      ready: 0,
      active: 0,
      indexed: 0,
      pending: 0,
      failed: 0,
    };
    for (const entry of allEntries) {
      const bucket = classifyEntry(entry, indexingAssetIds);
      result[bucket] += 1;
    }
    return result;
  }, [allEntries, indexingAssetIds]);

  const activeFilter: FilterKey =
    statusFilter === "ready" ||
    statusFilter === "active" ||
    statusFilter === "indexed" ||
    statusFilter === "pending" ||
    statusFilter === "failed"
      ? statusFilter
      : "all";

  const filteredEntries = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return allEntries.filter((entry) => {
      const matchesStatus =
        activeFilter === "all" ||
        classifyEntry(entry, indexingAssetIds) === activeFilter;
      if (!matchesStatus) return false;
      if (!query) return true;
      return (
        entry.job.file_name.toLowerCase().includes(query) ||
        entry.job.storage_path.toLowerCase().includes(query) ||
        (entry.asset?.original_filename.toLowerCase().includes(query) ?? false)
      );
    });
  }, [allEntries, activeFilter, indexingAssetIds, searchQuery]);

  const filterPills: ReadonlyArray<{ key: FilterKey; label: string; count: number }> = [
    { key: "all", label: "All", count: counts.all },
    { key: "ready", label: "Ready to Index", count: counts.ready },
    { key: "active", label: "Processing", count: counts.active },
    { key: "indexed", label: "Indexed", count: counts.indexed },
    { key: "pending", label: "Pending", count: counts.pending },
    { key: "failed", label: "Failed", count: counts.failed },
  ];

  return (
    <div className="flex flex-col gap-6">
      {/* Top Summary Metrics (exact 4-card row) */}
      <section
        aria-label="Archive summary metrics"
        className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <div className="flex flex-col justify-between gap-2 rounded-md border border-outline-variant bg-surface-container-lowest p-4">
          <div className="flex items-center justify-between">
            <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
              Total Discourses
            </span>
            <Library className="size-[18px] text-on-surface-variant" aria-hidden="true" />
          </div>
          <div className="font-serif text-[32px] leading-[40px] font-semibold tracking-[-0.25px] text-on-surface tabular-nums">
            {counts.all}
          </div>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-md border border-outline-variant bg-surface-container-lowest p-4">
          <div className="flex items-center justify-between">
            <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
              Indexed &amp; Searchable
            </span>
            <CheckCircle2 className="size-[18px] text-state-success" aria-hidden="true" />
          </div>
          <div className="font-serif text-[32px] leading-[40px] font-semibold tracking-[-0.25px] text-state-success tabular-nums">
            {counts.indexed}
          </div>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-md border border-outline-variant bg-surface-container-lowest p-4">
          <div className="flex items-center justify-between">
            <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
              Ready to Index
            </span>
            <BookOpen className="size-[18px] text-state-ready" aria-hidden="true" />
          </div>
          <div className="font-serif text-[32px] leading-[40px] font-semibold tracking-[-0.25px] text-state-ready tabular-nums">
            {counts.ready}
          </div>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-md border border-outline-variant bg-surface-container-lowest p-4">
          <div className="flex items-center justify-between">
            <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
              Processing
            </span>
            <RefreshCw
              className={cn(
                "size-[18px] text-state-active",
                counts.active > 0 && "animate-spin",
              )}
              aria-hidden="true"
            />
          </div>
          <div className="font-serif text-[32px] leading-[40px] font-semibold tracking-[-0.25px] text-state-active tabular-nums">
            {counts.active}
          </div>
        </div>
      </section>

      {feedback && (
        <Alert
          variant={feedback.type === "error" ? "destructive" : "default"}
          className={cn(
            "rounded-md",
            feedback.type === "success" &&
              "border-state-success/30 bg-state-success-container text-on-state-success-container",
            feedback.type === "warning" &&
              "border-state-ready/30 bg-state-ready-container text-on-state-ready-container",
            feedback.type === "error" &&
              "border-state-failed/30 bg-state-failed-container text-on-state-failed-container",
          )}
        >
          {feedback.type === "success" ? (
            <CheckCircle2 className="size-4" />
          ) : (
            <AlertCircle className="size-4" />
          )}
          <AlertTitle>{feedback.title}</AlertTitle>
          <AlertDescription className="text-current/90">
            {feedback.message}
          </AlertDescription>
        </Alert>
      )}

      {assetsWarning && (
        <Alert className="rounded-md border-state-ready/30 bg-state-ready-container text-on-state-ready-container">
          <AlertCircle className="size-4" />
          <AlertTitle>Asset statuses unavailable</AlertTitle>
          <AlertDescription className="text-on-state-ready-container/90">
            {assetsWarning}
          </AlertDescription>
        </Alert>
      )}

      {/* Search & Status Filter Pills */}
      <section
        aria-label="Filter discourses"
        className="flex flex-col justify-between gap-4 md:flex-row md:items-center"
      >
        <div
          className="flex flex-wrap items-center gap-2"
          role="tablist"
          aria-label="Status filters"
        >
          {filterPills.map((pill) => {
            const isSelected = activeFilter === pill.key;
            return (
              <button
                key={pill.key}
                type="button"
                role="tab"
                aria-selected={isSelected}
                onClick={() => setStatusFilter(pill.key)}
                className={cn(
                  "rounded-full px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] tabular-nums transition-colors duration-120 ease-out",
                  isSelected
                    ? "bg-primary text-primary-foreground"
                    : "border border-outline-variant bg-surface-container-lowest text-on-surface hover:bg-surface-container",
                )}
              >
                {pill.label} ({pill.count})
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2">
          <label className="relative flex w-full items-center md:w-72">
            <span className="sr-only">Search discourses</span>
            <Search
              className="pointer-events-none absolute left-3 size-[18px] text-on-surface-variant"
              aria-hidden="true"
            />
            <input
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder="Filter by title or filename…"
              className="min-h-[40px] w-full rounded border border-outline-variant bg-surface-container-lowest py-1 pr-4 pl-[40px] text-[13px] leading-[20px] text-on-surface placeholder:text-on-surface-variant focus:border-primary focus:ring-2 focus:ring-primary/20 focus:outline-none"
            />
          </label>
          <button
            type="button"
            onClick={() => void refreshLibrary()}
            disabled={isRefreshing || isLoading}
            aria-label="Refresh discourse library"
            title="Refresh"
            className="inline-flex size-[40px] shrink-0 items-center justify-center rounded border border-outline-variant bg-surface-container-lowest text-on-surface-variant transition-colors duration-120 ease-out hover:bg-surface-container hover:text-on-surface disabled:opacity-50"
          >
            <RefreshCw
              className={cn("size-4", isRefreshing && "animate-spin")}
              aria-hidden="true"
            />
          </button>
        </div>
      </section>

      {/* Discourse Pipeline Table */}
      <section
        aria-label="Discourse pipeline table"
        className="overflow-hidden rounded-md border border-outline-variant bg-surface-container-lowest"
      >
        {loadError ? (
          <div className="p-6">
            <Alert
              variant="destructive"
              className="border-state-failed/30 bg-state-failed-container text-on-state-failed-container"
            >
              <AlertCircle className="size-4" />
              <AlertTitle>Unable to load Discourse Library</AlertTitle>
              <AlertDescription className="text-on-state-failed-container/90">
                {loadError}
              </AlertDescription>
            </Alert>
          </div>
        ) : isLoading ? (
          <div className="divide-y divide-outline-variant" aria-busy="true">
            {[1, 2, 3].map((row) => (
              <div key={row} className="flex items-center justify-between gap-4 px-6 py-5">
                <div className="space-y-2">
                  <Skeleton className="h-4 w-72 bg-surface-container-high" />
                  <Skeleton className="h-3.5 w-48 bg-surface-container-high" />
                </div>
                <Skeleton className="h-8 w-24 rounded-full bg-surface-container-high" />
              </div>
            ))}
          </div>
        ) : filteredEntries.length === 0 ? (
          <div className="flex flex-col items-center px-6 py-14 text-center">
            <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-surface-container text-on-surface-variant">
              <Library className="size-5" aria-hidden="true" />
            </span>
            <p className="text-[16px] font-bold text-on-surface">
              No discourses found
            </p>
            <p className="mt-1 max-w-sm text-[13px] text-on-surface-variant">
              {allEntries.length === 0
                ? "Upload your first Hindi or Marathi recording to begin transcription and indexing."
                : "No entries match your current filter or search term."}
            </p>
            {allEntries.length === 0 && (
              <Link
                href="/upload"
                className="mt-4 inline-flex min-h-[36px] items-center gap-1.5 rounded bg-primary px-4 py-1 text-[12px] font-bold tracking-[0.25px] text-primary-foreground transition-colors duration-120 ease-out hover:bg-primary-container"
              >
                <Upload className="size-4" aria-hidden="true" />
                <span>Upload Discourse</span>
              </Link>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-outline-variant bg-surface-container-low">
                  <th
                    scope="col"
                    className="px-6 py-4 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant"
                  >
                    Discourse &amp; Audio File
                  </th>
                  <th
                    scope="col"
                    className="px-4 py-4 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant"
                  >
                    Language
                  </th>
                  <th
                    scope="col"
                    className="px-4 py-4 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant"
                  >
                    Transcription
                  </th>
                  <th
                    scope="col"
                    className="px-6 py-4 text-right text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant"
                  >
                    Action
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline-variant">
                {filteredEntries.map((entry) => {
                  const { job, asset } = entry;
                  const jobStatusUpper = job.status.toUpperCase();
                  const assetStatusUpper = (asset?.status ?? "").toUpperCase();
                  const isIndexing =
                    asset !== null &&
                    (indexingAssetIds.has(asset.id) ||
                      assetStatusUpper === "INDEXING");
                  const canIndex = canIndexAsset(job, asset) && !isIndexing;
                  const isRetryIndex =
                    canIndex && assetStatusUpper === "FAILED";
                  const isExpanded = expandedIds.has(job.id);

                  return (
                    <Fragment key={job.id}>
                      <tr className="transition-colors duration-120 ease-out hover:bg-surface-container-low/60">
                        <td className="px-6 py-4">
                          <button
                            type="button"
                            onClick={() => toggleExpanded(job.id)}
                            aria-expanded={isExpanded}
                            className="flex max-w-md flex-col gap-1 text-left"
                          >
                            <span className="break-words text-[16px] leading-[24px] font-bold text-on-surface hover:text-primary">
                              {asset?.original_filename ?? job.file_name}
                            </span>
                            <span className="font-mono text-[12px] leading-[16px] tracking-[0.2px] text-on-surface-variant tabular-nums">
                              {getMetadataLine(entry)}
                            </span>
                          </button>
                          {job.error_message && (
                            <p className="mt-1.5 max-w-md text-[12px] leading-[18px] text-state-failed">
                              {job.error_message}
                            </p>
                          )}
                        </td>

                        <td className="px-4 py-4 whitespace-nowrap">
                          <span className="inline-flex items-center rounded-full border border-outline-variant bg-surface-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
                            {getLanguageLabel(job.language)}
                          </span>
                        </td>

                        <td className="px-4 py-4 whitespace-nowrap">
                          <JobStatusBadge status={job.status} />
                        </td>

                        <td className="px-6 py-4 text-right whitespace-nowrap">
                          {isIndexing ? (
                            <span className="inline-flex items-center gap-1.5 text-[13px] leading-[20px] font-bold text-state-active">
                              <RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />
                              <span>Indexing…</span>
                            </span>
                          ) : canIndex && asset ? (
                            isRetryIndex ? (
                              <button
                                type="button"
                                onClick={() =>
                                  void indexAsset(job.file_name, asset.id)
                                }
                                className="inline-flex min-h-[36px] items-center gap-1 rounded border border-outline-variant bg-surface-container-lowest px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-state-failed transition-colors duration-120 ease-out hover:bg-state-failed-container"
                              >
                                <RefreshCw className="size-4" aria-hidden="true" />
                                <span>Retry</span>
                              </button>
                            ) : (
                              <button
                                type="button"
                                onClick={() =>
                                  void indexAsset(job.file_name, asset.id)
                                }
                                className="inline-flex min-h-[36px] items-center gap-1 rounded bg-primary px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-primary-foreground transition-colors duration-120 ease-out hover:bg-primary-container"
                              >
                                <Zap className="size-4" aria-hidden="true" />
                                <span>Index Now</span>
                              </button>
                            )
                          ) : assetStatusUpper === "INDEXED" ? (
                            <span className="text-[13px] leading-[20px] font-bold text-state-success">
                              Searchable
                            </span>
                          ) : jobStatusUpper === "PENDING" ? (
                            <span className="text-[13px] leading-[20px] text-on-surface-variant">
                              Queued
                            </span>
                          ) : jobStatusUpper === "CLAIMED" ||
                            jobStatusUpper === "DOWNLOADING" ||
                            jobStatusUpper === "TRANSCRIBING" ? (
                            <span className="text-[13px] leading-[20px] text-on-surface-variant">
                              Awaiting transcript
                            </span>
                          ) : jobStatusUpper === "FAILED" ? (
                            <span className="text-[13px] leading-[20px] text-state-failed">
                              Transcription failed
                            </span>
                          ) : (
                            <span className="text-[13px] leading-[20px] text-on-surface-variant">
                              —
                            </span>
                          )}
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr className="bg-surface-container-low/50">
                          <td colSpan={4} className="px-6 py-4">
                            <dl className="grid gap-3 text-[12px] sm:grid-cols-2 lg:grid-cols-4">
                              <div>
                                <dt className="font-bold text-on-surface-variant">
                                  Job ID
                                </dt>
                                <dd className="mt-0.5 break-all font-mono text-on-surface">
                                  {job.id}
                                </dd>
                              </div>
                              <div>
                                <dt className="font-bold text-on-surface-variant">
                                  Asset ID
                                </dt>
                                <dd className="mt-0.5 break-all font-mono text-on-surface">
                                  {asset?.id ?? "—"}
                                </dd>
                              </div>
                              <div>
                                <dt className="font-bold text-on-surface-variant">
                                  Bucket
                                </dt>
                                <dd className="mt-0.5 font-mono text-on-surface">
                                  {job.bucket_name}
                                </dd>
                              </div>
                              <div>
                                <dt className="font-bold text-on-surface-variant">
                                  Uploaded
                                </dt>
                                <dd className="mt-0.5 font-mono text-on-surface tabular-nums">
                                  {formatDateTime(job.created_at)}
                                </dd>
                              </div>
                              <div className="sm:col-span-2 lg:col-span-4">
                                <dt className="font-bold text-on-surface-variant">
                                  Storage Path
                                </dt>
                                <dd className="mt-0.5 break-all font-mono text-on-surface">
                                  {job.storage_path}
                                </dd>
                              </div>
                            </dl>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
