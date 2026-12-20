import { ChevronLeft, ChevronRight } from "lucide-react";

interface TablePagerProps {
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  /** Rows on screen right now */
  itemCount: number;
  /** What the rows are, e.g. "orders" */
  noun: string;
  pageSizes?: number[];
  fetching?: boolean;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (pageSize: number) => void;
}

function buildPageRange(current: number, total: number): (number | "ellipsis")[] {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  const pages: (number | "ellipsis")[] = [1];
  const start = Math.max(2, current - 1);
  const end = Math.min(total - 1, current + 1);
  if (start > 2) pages.push("ellipsis");
  for (let p = start; p <= end; p++) pages.push(p);
  if (end < total - 1) pages.push("ellipsis");
  pages.push(total);
  return pages;
}

const STEP_BUTTON =
  "px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-40 disabled:cursor-not-allowed inline-flex items-center gap-1 font-semibold";

/** The footer of a long table: which rows are shown, how many there are, and buttons to the rest. */
export function TablePager({
  page,
  pageSize,
  total,
  totalPages,
  itemCount,
  noun,
  pageSizes = [25, 50, 100],
  fetching = false,
  onPageChange,
  onPageSizeChange,
}: TablePagerProps) {
  const startItem = (page - 1) * pageSize + 1;
  const endItem = startItem + itemCount - 1;

  return (
    <div className="px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/70 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs">
      <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
        <span>
          Showing{" "}
          <span className="font-bold text-slate-800 dark:text-slate-200 tabular-nums">
            {startItem}–{endItem}
          </span>{" "}
          of{" "}
          <span className="font-bold text-slate-800 dark:text-slate-200 tabular-nums">
            {total.toLocaleString()}
          </span>{" "}
          {noun}
        </span>

        {onPageSizeChange && (
          <label className="flex items-center gap-1.5">
            <span className="text-[11px]">Rows:</span>
            <select
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="text-xs px-2 py-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200 focus:outline-hidden"
            >
              {pageSizes.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <div className="flex items-center gap-1">
        <button
          type="button"
          disabled={page <= 1 || fetching}
          onClick={() => onPageChange(page - 1)}
          className={STEP_BUTTON}
        >
          <ChevronLeft className="w-3.5 h-3.5" />
          Prev
        </button>

        {buildPageRange(page, Math.max(1, totalPages)).map((item, i) =>
          item === "ellipsis" ? (
            <span key={`el-${i}`} className="px-2 text-slate-400 select-none">
              ...
            </span>
          ) : (
            <button
              key={item}
              type="button"
              disabled={fetching}
              aria-current={item === page ? "page" : undefined}
              onClick={() => onPageChange(item)}
              className={`min-w-[30px] h-[30px] px-2 rounded-lg text-xs font-bold tabular-nums transition-colors ${
                item === page
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700"
              }`}
            >
              {item}
            </button>
          )
        )}

        <button
          type="button"
          disabled={page >= totalPages || fetching}
          onClick={() => onPageChange(page + 1)}
          className={STEP_BUTTON}
        >
          Next
          <ChevronRight className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}
