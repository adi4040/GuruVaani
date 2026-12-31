import { Badge } from "@guruvaani/ui/components/badge";
import { cn } from "@guruvaani/ui/lib/utils";
import {
  AlertCircle,
  AudioWaveform,
  Ban,
  BookOpen,
  CheckCircle2,
  Clock,
  Package,
  RefreshCw,
  Upload,
} from "lucide-react";

import { normalizeAssetDisplayStatus } from "@/lib/format";

type SemanticGroup =
  | "pending"
  | "active"
  | "ready"
  | "success"
  | "failed"
  | "aborted";

const SEMANTIC_BADGE_STYLES: Record<SemanticGroup, string> = {
  pending:
    "border-transparent bg-state-pending-container text-on-state-pending-container",
  active:
    "border-transparent bg-state-active-container text-on-state-active-container",
  ready:
    "border-transparent bg-state-ready-container text-on-state-ready-container",
  success:
    "border-transparent bg-state-success-container text-on-state-success-container",
  failed:
    "border-transparent bg-state-failed-container text-on-state-failed-container",
  aborted:
    "border-transparent bg-state-aborted-container text-on-state-aborted-container",
};

function resolveJobSemanticGroup(status: string): SemanticGroup {
  switch (status.toUpperCase()) {
    case "TRANSCRIBED":
      return "ready";
    case "CLAIMED":
    case "DOWNLOADING":
    case "TRANSCRIBING":
      return "active";
    case "FAILED":
      return "failed";
    case "PENDING":
    default:
      return "pending";
  }
}

function resolveAssetSemanticGroup(status: string): SemanticGroup {
  switch (status.toUpperCase()) {
    case "INDEXED":
      return "success";
    case "INDEXING":
    case "PROCESSING":
      return "active";
    case "FAILED":
      return "failed";
    case "ABORTED":
      return "aborted";
    case "INGESTED":
    case "UPLOADING":
    case "UPLOADED":
    case "PENDING":
    default:
      return "pending";
  }
}

function JobStatusIcon({ status }: { status: string }) {
  switch (status.toUpperCase()) {
    case "TRANSCRIBED":
      return <BookOpen className="size-3.5" aria-hidden="true" />;
    case "TRANSCRIBING":
      return <AudioWaveform className="size-3.5" aria-hidden="true" />;
    case "CLAIMED":
    case "DOWNLOADING":
      return <RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />;
    case "FAILED":
      return <AlertCircle className="size-3.5" aria-hidden="true" />;
    case "PENDING":
    default:
      return <Clock className="size-3.5" aria-hidden="true" />;
  }
}

function AssetStatusIcon({ status }: { status: string }) {
  switch (status.toUpperCase()) {
    case "INDEXED":
      return <CheckCircle2 className="size-3.5" aria-hidden="true" />;
    case "INDEXING":
    case "PROCESSING":
      return <RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />;
    case "INGESTED":
      return <Package className="size-3.5" aria-hidden="true" />;
    case "FAILED":
      return <AlertCircle className="size-3.5" aria-hidden="true" />;
    case "ABORTED":
      return <Ban className="size-3.5" aria-hidden="true" />;
    case "UPLOADED":
    case "UPLOADING":
      return <Upload className="size-3.5" aria-hidden="true" />;
    case "PENDING":
    default:
      return <Clock className="size-3.5" aria-hidden="true" />;
  }
}

export function JobStatusBadge({ status }: { status: string }) {
  const group = resolveJobSemanticGroup(status);
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1 rounded-full px-3 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px]",
        SEMANTIC_BADGE_STYLES[group],
      )}
    >
      <JobStatusIcon status={status} />
      <span>{status.toUpperCase()}</span>
    </Badge>
  );
}

export function AssetStatusBadge({ status }: { status: string }) {
  const group = resolveAssetSemanticGroup(status);
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1 rounded-full px-3 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px]",
        SEMANTIC_BADGE_STYLES[group],
      )}
    >
      <AssetStatusIcon status={status} />
      <span>{normalizeAssetDisplayStatus(status)}</span>
    </Badge>
  );
}
