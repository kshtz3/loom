import { useMemo, useState } from "react";

export type DiffRowKind = "file" | "hunk" | "add" | "del" | "ctx" | "meta";

export interface DiffRow {
  kind: DiffRowKind;
  text: string;
  oldNo: number | null;
  newNo: number | null;
}

const HUNK_HEADER = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/;
const META_PREFIXES = ["index ", "--- ", "+++ ", "new file", "deleted file", "similarity ", "rename ", "old mode", "new mode", "Binary files"];

/** Turn unified diff text into rows that carry the old and new line numbers. */
export function parseUnifiedDiff(text: string): DiffRow[] {
  const rows: DiffRow[] = [];
  let oldNo = 0;
  let newNo = 0;
  let inHunk = false;
  for (const line of text.split("\n")) {
    if (line.startsWith("diff --git")) {
      inHunk = false;
      rows.push({ kind: "file", text: line.replace(/^diff --git /, ""), oldNo: null, newNo: null });
      continue;
    }
    const header = HUNK_HEADER.exec(line);
    if (header) {
      inHunk = true;
      oldNo = Number(header[1]);
      newNo = Number(header[2]);
      rows.push({ kind: "hunk", text: line, oldNo: null, newNo: null });
      continue;
    }
    if (!inHunk) {
      if (line && META_PREFIXES.some((p) => line.startsWith(p))) {
        rows.push({ kind: "meta", text: line, oldNo: null, newNo: null });
      }
      continue;
    }
    if (line.startsWith("+")) {
      rows.push({ kind: "add", text: line.slice(1), oldNo: null, newNo: newNo++ });
    } else if (line.startsWith("-")) {
      rows.push({ kind: "del", text: line.slice(1), oldNo: oldNo++, newNo: null });
    } else if (line.startsWith("\\")) {
      rows.push({ kind: "meta", text: line, oldNo: null, newNo: null });
    } else if (line !== "" || oldNo > 0) {
      rows.push({ kind: "ctx", text: line.slice(1), oldNo: oldNo++, newNo: newNo++ });
    }
  }
  return rows;
}

interface SplitRow {
  left: DiffRow | null;
  right: DiffRow | null;
  full: DiffRow | null;
}

/** Pair deletions with the additions that follow them so both sides align. */
export function toSplitRows(rows: DiffRow[]): SplitRow[] {
  const out: SplitRow[] = [];
  let i = 0;
  while (i < rows.length) {
    const row = rows[i];
    if (row.kind === "del") {
      const dels: DiffRow[] = [];
      const adds: DiffRow[] = [];
      while (i < rows.length && rows[i].kind === "del") dels.push(rows[i++]);
      while (i < rows.length && rows[i].kind === "add") adds.push(rows[i++]);
      const n = Math.max(dels.length, adds.length);
      for (let k = 0; k < n; k++) out.push({ left: dels[k] ?? null, right: adds[k] ?? null, full: null });
      continue;
    }
    if (row.kind === "add") {
      out.push({ left: null, right: row, full: null });
    } else if (row.kind === "ctx") {
      out.push({ left: row, right: row, full: null });
    } else {
      out.push({ left: null, right: null, full: row });
    }
    i++;
  }
  return out;
}

function Cell({ row, side }: { row: DiffRow | null; side: "old" | "new" }) {
  if (!row) return <div className="diff-cell empty" />;
  const no = side === "old" ? row.oldNo : row.newNo;
  return (
    <div className={`diff-cell ${row.kind}`}>
      <span className="diff-ln">{no ?? ""}</span>
      <span className="diff-text">{row.text}</span>
    </div>
  );
}

export function DiffViewer({
  diff,
  emptyLabel = "No changes.",
  initialMode = "unified",
}: {
  diff: string;
  emptyLabel?: string;
  initialMode?: "unified" | "split";
}) {
  const [mode, setMode] = useState<"unified" | "split">(initialMode);
  const rows = useMemo(() => parseUnifiedDiff(diff || ""), [diff]);
  const split = useMemo(() => (mode === "split" ? toSplitRows(rows) : []), [mode, rows]);
  if (rows.length === 0) return <div className="muted small diff-empty">{emptyLabel}</div>;
  return (
    <div className="diff-viewer" data-mode={mode}>
      <div className="row diff-toolbar" role="group" aria-label="Diff layout">
        <button type="button" className={`btn small ${mode === "unified" ? "primary" : "ghost"}`} aria-pressed={mode === "unified"} onClick={() => setMode("unified")}>
          Unified
        </button>
        <button type="button" className={`btn small ${mode === "split" ? "primary" : "ghost"}`} aria-pressed={mode === "split"} onClick={() => setMode("split")}>
          Split
        </button>
      </div>
      <div className="diff-body">
        {mode === "unified"
          ? rows.map((r, i) =>
              r.kind === "add" || r.kind === "del" || r.kind === "ctx" ? (
                <div key={i} className={`diff-line ${r.kind === "ctx" ? "" : r.kind}`}>
                  <span className="diff-ln">{r.newNo ?? r.oldNo}</span>
                  <span className="diff-text">{(r.kind === "add" ? "+" : r.kind === "del" ? "-" : " ") + r.text}</span>
                </div>
              ) : (
                <div key={i} className={`diff-line diff-${r.kind}`}>
                  <span className="diff-ln" />
                  <span className="diff-text">{r.text}</span>
                </div>
              ),
            )
          : split.map((s, i) =>
              s.full ? (
                <div key={i} className={`diff-line diff-${s.full.kind}`}>
                  <span className="diff-ln" />
                  <span className="diff-text">{s.full.text}</span>
                </div>
              ) : (
                <div key={i} className="diff-split-row">
                  <Cell row={s.left} side="old" />
                  <Cell row={s.right} side="new" />
                </div>
              ),
            )}
      </div>
    </div>
  );
}
