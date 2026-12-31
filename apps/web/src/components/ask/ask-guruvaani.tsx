"use client";

import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@guruvaani/ui/components/alert";
import { Skeleton } from "@guruvaani/ui/components/skeleton";
import {
  AlertCircle,
  BookOpen,
  CalendarClock,
  CheckCheck,
  FileAudio,
  Library,
  Pencil,
  Play,
  RefreshCw,
  Search,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useRef, type FormEvent } from "react";

import { useWorkspaceState } from "@/components/workspace-state-provider";
import {
  canIndexAsset,
  formatTimeRange,
  getLanguageLabel,
  joinJobsAndAssets,
} from "@/lib/format";

const MAX_QUESTION_LENGTH = 2000;

const SAMPLE_QUESTIONS: ReadonlyArray<{ label: string; query: string }> = [
  {
    label: "Meditation & stillness",
    query: "What does Swamiji say about meditation?",
  },
  {
    label: "ध्यान और मन की शांति",
    query: "ध्यान करते समय मन को कैसे शांत रखें?",
  },
  {
    label: "कर्मयोगाचे महत्त्व (मराठी)",
    query: "कर्मयोगाचे दैनंदिन जीवनातील महत्त्व काय आहे?",
  },
];

export function AskGuruVaani() {
  const inputRef = useRef<HTMLInputElement | null>(null);

  const {
    archiveStatus,
    ask: { question, isLoading, error, result, setQuestion, submitQuestion },
    library: { jobs, assets },
  } = useWorkspaceState();

  const indexedCount =
    archiveStatus.state === "ready" ? archiveStatus.indexedCount : null;

  const readyToIndexCount = useMemo(() => {
    const entries = joinJobsAndAssets(jobs, assets);
    return entries.filter((entry) => canIndexAsset(entry.job, entry.asset))
      .length;
  }, [jobs, assets]);

  const trimmed = question.trim();
  const canSubmit =
    trimmed.length > 0 && trimmed.length <= MAX_QUESTION_LENGTH && !isLoading;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    void submitQuestion(question);
  }

  function handleSampleClick(query: string) {
    setQuestion(query);
    void submitQuestion(query);
  }

  function handleRephrase() {
    inputRef.current?.focus();
    inputRef.current?.select();
  }

  const hasGroundedSources =
    result !== null && result.answer !== "IDK" && result.sources.length > 0;

  const isIdkResponse =
    result !== null && (result.answer === "IDK" || result.sources.length === 0);

  const showResultsSection = isLoading || error !== null || result !== null;

  return (
    <div className="flex flex-col gap-8">
      {/* Calm Inquiry Header & Single-Row Search Bar */}
      <section aria-labelledby="ask-heading" className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <h1
            id="ask-heading"
            className="font-serif text-[30px] leading-[38px] font-semibold tracking-[-0.25px] text-on-surface text-balance sm:text-[40px] sm:leading-[48px] sm:tracking-[-0.5px]"
          >
            Seek Swamiji’s Teachings
          </h1>
          <p className="max-w-2xl text-[17px] leading-[28px] text-on-surface-variant text-pretty">
            Ask a question in English, हिन्दी, or मराठी. Every answer is
            grounded strictly in verified discourse passages with exact audio
            timestamps.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <div className="flex flex-col gap-2 sm:flex-row">
            <label className="relative flex flex-1 items-center">
              <span className="sr-only">Ask GuruVaani a question</span>
              <Search
                className="pointer-events-none absolute left-4 size-[22px] text-on-surface-variant"
                aria-hidden="true"
              />
              <input
                ref={inputRef}
                type="search"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="What does Swamiji say about meditation?"
                maxLength={MAX_QUESTION_LENGTH}
                disabled={isLoading}
                className="min-h-[52px] w-full rounded-md border border-outline-variant bg-surface-container-lowest py-2 pr-4 pl-[48px] text-[17px] leading-[28px] text-on-surface placeholder:text-on-surface-variant focus:border-primary focus:ring-2 focus:ring-primary/20 focus:outline-none disabled:opacity-60"
              />
            </label>
            <button
              type="submit"
              disabled={!canSubmit}
              className="inline-flex min-h-[52px] shrink-0 items-center justify-center gap-2 rounded-md bg-primary px-8 py-2 text-[14px] leading-[20px] font-bold tracking-[0.1px] text-primary-foreground transition-colors duration-120 ease-out hover:bg-primary-container disabled:pointer-events-none disabled:opacity-50"
            >
              {isLoading && (
                <RefreshCw className="size-4 animate-spin" aria-hidden="true" />
              )}
              <span>{isLoading ? "Searching…" : "Ask GuruVaani"}</span>
            </button>
          </div>

          {/* Quick-Start Sample Questions */}
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
              Try asking:
            </span>
            {SAMPLE_QUESTIONS.map((sample) => (
              <button
                key={sample.query}
                type="button"
                disabled={isLoading}
                onClick={() => handleSampleClick(sample.query)}
                className="rounded-full border border-outline-variant bg-surface-container-low px-4 py-1 text-[13px] leading-[20px] text-on-surface transition-colors duration-120 ease-out hover:bg-surface-container disabled:opacity-50"
              >
                {sample.label}
              </button>
            ))}
          </div>
        </form>
      </section>

      {/* Results Section */}
      {showResultsSection && (
        <section aria-labelledby="results-heading" className="flex flex-col gap-6">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-outline-variant pb-2">
            <div className="flex items-center gap-2">
              <h2
                id="results-heading"
                className="font-serif text-[24px] leading-[32px] font-semibold text-on-surface"
              >
                Grounded Passages
              </h2>
              {!isLoading && result !== null && (
                <span
                  className={
                    hasGroundedSources
                      ? "inline-flex h-[24px] min-w-[24px] items-center justify-center rounded-full bg-primary px-2 text-[12px] leading-[16px] font-bold text-primary-foreground tabular-nums"
                      : "inline-flex h-[24px] min-w-[24px] items-center justify-center rounded-full bg-surface-container-highest px-2 text-[12px] leading-[16px] font-bold text-on-surface-variant tabular-nums"
                  }
                >
                  {hasGroundedSources ? Math.min(3, result.sources.length) : 0}
                </span>
              )}
            </div>

            {!isLoading && hasGroundedSources && result && (
              <span className="inline-flex items-center gap-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
                <CheckCheck
                  className="size-4 text-state-success"
                  aria-hidden="true"
                />
                <span>
                  {Math.min(3, result.sources.length)} verified audio{" "}
                  {result.sources.length === 1 ? "citation" : "citations"}
                </span>
              </span>
            )}

            {!isLoading && isIdkResponse && (
              <span className="text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
                No verified citation matched
              </span>
            )}
          </div>

          {error && (
            <Alert
              variant="destructive"
              className="rounded-md border-state-failed/30 bg-state-failed-container text-on-state-failed-container"
            >
              <AlertCircle className="size-4" />
              <AlertTitle>Query failed</AlertTitle>
              <AlertDescription className="text-on-state-failed-container/90">
                {error}
              </AlertDescription>
            </Alert>
          )}

          {isLoading && (
            <div className="flex flex-col gap-6" aria-live="polite" aria-busy="true">
              {[1, 2].map((index) => (
                <div
                  key={index}
                  className="flex flex-col gap-4 rounded-md border border-outline-variant bg-surface-container-lowest p-6"
                >
                  <div className="flex items-center justify-between gap-2">
                    <Skeleton className="h-5 w-40 bg-surface-container-high" />
                    <Skeleton className="h-6 w-20 rounded-full bg-surface-container-high" />
                  </div>
                  <div className="space-y-2">
                    <Skeleton className="h-4 w-full bg-surface-container-high" />
                    <Skeleton className="h-4 w-5/6 bg-surface-container-high" />
                  </div>
                  <div className="flex items-center justify-between border-t border-outline-variant pt-4">
                    <Skeleton className="h-4 w-52 bg-surface-container-high" />
                    <Skeleton className="h-9 w-32 rounded-full bg-surface-container-high" />
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Grounded Source Cards (Max 3) */}
          {!isLoading && hasGroundedSources && result && (
            <div className="flex flex-col gap-6">
              {result.sources.slice(0, 3).map((source, index, list) => {
                const range = formatTimeRange(source.start_sec, source.end_sec);

                return (
                  <article
                    key={`${source.doc_id}-${index}`}
                    className="flex flex-col gap-4 rounded-md border border-outline-variant bg-surface-container-lowest p-6 transition-colors duration-240 ease-archival-enter hover:border-outline"
                  >
                    <header className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-[16px] leading-[24px] font-bold text-primary">
                          Swamiji says…
                        </span>
                        <span className="font-mono text-[12px] leading-[16px] tracking-[0.2px] text-on-surface-variant tabular-nums">
                          Source {index + 1} of {list.length}
                        </span>
                      </div>
                      {source.language && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-outline-variant bg-surface-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-surface-variant">
                          {getLanguageLabel(source.language)}
                        </span>
                      )}
                    </header>

                    <p className="text-[17px] leading-[28px] text-on-surface text-pretty">
                      {source.summary}
                    </p>

                    <footer className="flex flex-wrap items-center justify-between gap-4 border-t border-outline-variant pt-4">
                      <div className="inline-flex min-w-0 items-center gap-2 text-on-surface-variant">
                        <FileAudio
                          className="size-[18px] shrink-0"
                          aria-hidden="true"
                        />
                        <span
                          className="truncate font-mono text-[13px] leading-[18px] font-medium"
                          title={source.file ?? undefined}
                        >
                          {source.file ?? "Unknown source file"}
                        </span>
                      </div>
                      <span className="inline-flex min-h-[36px] shrink-0 items-center gap-1 rounded-full border border-outline-variant bg-surface-container-high px-4 py-1 font-mono text-[13px] leading-[18px] font-medium text-primary tabular-nums transition-colors duration-120 ease-out hover:bg-surface-variant">
                        <Play className="size-[16px] fill-current" aria-hidden="true" />
                        <span>{range}</span>
                      </span>
                    </footer>
                  </article>
                );
              })}
            </div>
          )}

          {/* Graceful No Grounded Passage Found State */}
          {!isLoading && isIdkResponse && (
            <div className="flex flex-col items-center gap-6 rounded-md border border-dashed border-outline-variant bg-surface-container-low p-8 text-center">
              <div className="flex size-12 items-center justify-center rounded-full bg-surface-container text-ochre">
                <BookOpen className="size-6" aria-hidden="true" />
              </div>

              <div className="flex max-w-lg flex-col gap-2">
                <h3 className="font-serif text-[24px] leading-[32px] font-semibold text-on-surface text-balance">
                  No Grounded Passage Found
                </h3>
                <p className="text-[15px] leading-[24px] text-on-surface-variant text-pretty">
                  {indexedCount === null
                    ? "None of the currently indexed discourses contain a verified passage answering this question. GuruVaani only presents teachings directly backed by Swamiji’s recorded words."
                    : indexedCount === 0
                      ? "There are currently no indexed discourses in the archive. GuruVaani only presents teachings directly backed by Swamiji’s recorded words."
                      : `None of the ${indexedCount} currently indexed ${indexedCount === 1 ? "discourse contains" : "discourses contain"} a verified passage answering this question. GuruVaani only presents teachings directly backed by Swamiji’s recorded words.`}
                </p>
              </div>

              {readyToIndexCount > 0 && (
                <div className="flex w-full max-w-lg items-center gap-4 rounded border border-outline-variant bg-surface-container-lowest p-4 text-left">
                  <CalendarClock
                    className="size-5 shrink-0 text-state-ready"
                    aria-hidden="true"
                  />
                  <div className="flex flex-col gap-1">
                    <span className="text-[14px] leading-[20px] font-bold tracking-[0.1px] text-on-surface">
                      Newer discourses may still need indexing
                    </span>
                    <p className="text-[13px] leading-[20px] text-on-surface-variant text-pretty">
                      {readyToIndexCount} recently transcribed{" "}
                      {readyToIndexCount === 1 ? "talk" : "talks"} in the
                      Discourse Library{" "}
                      {readyToIndexCount === 1 ? "is" : "are"} awaiting manual
                      indexing before their passages become searchable here.
                    </p>
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-center gap-2">
                <Link
                  href="/library"
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md bg-primary px-6 py-1 text-[14px] leading-[20px] font-bold tracking-[0.1px] text-primary-foreground transition-colors duration-120 ease-out hover:bg-primary-container"
                >
                  <Library className="size-[18px]" aria-hidden="true" />
                  <span>Check Discourse Library</span>
                </Link>
                <button
                  type="button"
                  onClick={handleRephrase}
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border border-outline-variant bg-surface-container-lowest px-6 py-1 text-[14px] leading-[20px] font-bold tracking-[0.1px] text-on-surface transition-colors duration-120 ease-out hover:bg-surface-container"
                >
                  <Pencil className="size-[18px]" aria-hidden="true" />
                  <span>Rephrase Question</span>
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
