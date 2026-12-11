"use client";

import React from "react";

interface MetricValueLoaderProps {
  /** Tailwind width class, e.g. "w-24", "w-16" */
  width?: string;
  /** Tailwind height class, e.g. "h-7" for hero numbers, "h-4" for badges/captions */
  height?: string;
  /** Optional extra classes */
  className?: string;
  /** Optional subtle tint */
  tone?: "default" | "emerald" | "blue" | "purple" | "amber" | "rose";
}

const TONE_CLASSES: Record<NonNullable<MetricValueLoaderProps["tone"]>, string> = {
  default: "bg-slate-200/80 dark:bg-slate-700/70",
  emerald: "bg-emerald-200/70 dark:bg-emerald-900/50",
  blue: "bg-blue-200/70 dark:bg-blue-900/50",
  purple: "bg-purple-200/70 dark:bg-purple-900/50",
  amber: "bg-amber-200/70 dark:bg-amber-900/50",
  rose: "bg-rose-200/70 dark:bg-rose-900/50",
};

/**
 * Inline shimmer placeholder sized to sit directly over a dynamic number or badge
 * while keeping the surrounding card chrome, titles, icons, and labels visible.
 */
export function MetricValueLoader({
  width = "w-24",
  height = "h-7",
  className = "",
  tone = "default",
}: MetricValueLoaderProps) {
  return (
    <span
      aria-label="Loading value"
      className={`inline-block align-middle rounded-md animate-pulse ${TONE_CLASSES[tone]} ${width} ${height} ${className}`}
    />
  );
}
