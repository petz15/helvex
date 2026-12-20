"use client";

import { useState } from "react";
import { Check, Download, Loader2 } from "lucide-react";
import { enqueueCSVExport } from "@/lib/api";
import type { CompanyFilters } from "@/lib/types";
import { useApiErrorHandler } from "@/lib/use-api-error";
import { useI18n } from "@/i18n/context";

/**
 * Queues a background CSV export (`POST /jobs/enqueue/csv-export`) for the given filters.
 * The file is downloaded from the Jobs page when ready. Tier cap and credit charge are applied server-side.
 */
export function QueueExportButton({
  filters,
  label,
  title,
  className,
  iconSize = 11,
}: {
  filters: CompanyFilters;
  label?: string;
  title?: string;
  className?: string;
  iconSize?: number;
}) {
  const { dict } = useI18n();
  const handleApiError = useApiErrorHandler();
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  async function queue() {
    setState("busy");
    setMessage(null);
    try {
      await enqueueCSVExport(filters);
      setState("done");
      setMessage(dict.app.dashboard.exportQueued);
    } catch (err) {
      if (handleApiError(err)) {
        setState("idle");
      } else {
        setState("error");
        setMessage(err instanceof Error ? err.message : "Failed to queue export");
      }
    } finally {
      setTimeout(() => {
        setState("idle");
        setMessage(null);
      }, 6000);
    }
  }

  const Icon = state === "busy" ? Loader2 : state === "done" ? Check : Download;
  return (
    <span className="inline-flex items-center gap-1.5">
      <button
        type="button"
        onClick={queue}
        disabled={state === "busy"}
        title={message ?? title}
        className={className}
      >
        <Icon size={iconSize} className={state === "busy" ? "animate-spin" : undefined} />
        {label}
      </button>
      {message && label && (
        <span role="status" className={`text-xs ${state === "error" ? "text-red-600" : "text-green-700"}`}>
          {message}
        </span>
      )}
    </span>
  );
}
