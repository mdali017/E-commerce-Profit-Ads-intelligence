"use client";

import React from "react";

interface AutoSyncTimestampProps {
  lastUpdatedAt: Date | null;
  nextUpdateAt: Date | null;
  isUpdating?: boolean;
  className?: string;
}

function formatSyncClock(d: Date): string {
  return d.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/**
 * Tiny, low-emphasis, non-focusable status line displaying when data was last
 * updated and when the next automatic background refresh will run.
 */
export function AutoSyncTimestamp({
  lastUpdatedAt,
  nextUpdateAt,
  isUpdating = false,
  className = "",
}: AutoSyncTimestampProps) {
  const text =
    lastUpdatedAt && nextUpdateAt
      ? `Updated ${formatSyncClock(lastUpdatedAt)} · Next update ${formatSyncClock(nextUpdateAt)}`
      : isUpdating
      ? "Updating..."
      : "";

  if (!text) return null;

  return (
    <p
      aria-hidden="true"
      className={`text-[10.5px] leading-none text-slate-400/75 dark:text-slate-500/80 select-none pointer-events-none tracking-tight pr-0.5 ${className}`}
    >
      {text}
    </p>
  );
}
