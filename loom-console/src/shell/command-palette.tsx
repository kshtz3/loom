import { useEffect, useMemo, useState } from "react";
import { Command } from "lucide-react";
import { ROUTES, navigate } from "../routes.ts";
import { THEME_OPTIONS, setProjectId, setState, setTheme, useConsoleStore } from "../core/store.ts";
import {
  selectActivitySection,
  setBottomTab,
  setRightTab,
  toggleBottomPanel,
  toggleRightPanel,
} from "../core/workbench-store.ts";
import { Modal, focusOnMount } from "../ui/shared.tsx";

interface PaletteEntry {
  id: string;
  label: string;
  meta: string;
  keywords: string;
  run: () => void;
}

export function CommandPalette() {
  const { paletteOpen, projects, theme } = useConsoleStore();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setState({ paletteOpen: !paletteOpen });
      } else if (e.key === "Escape" && paletteOpen) {
        setState({ paletteOpen: false });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [paletteOpen]);

  useEffect(() => {
    if (paletteOpen) {
      setQuery("");
      setActiveIdx(0);
    }
  }, [paletteOpen]);

  const entries = useMemo<PaletteEntry[]>(() => {
    const routeItems: PaletteEntry[] = ROUTES.map((r) => ({
      id: `route:${r.path}`,
      label: r.label,
      meta: `Go to ${r.path}`,
      keywords: `${r.label} ${r.path} ${r.keywords}`,
      run: () => navigate(r.path),
    }));
    const projectItems: PaletteEntry[] = projects.map((p) => ({
      id: `proj:${p.id}`,
      label: `Switch workspace: ${p.name}`,
      meta: p.root_path,
      keywords: `${p.id} ${p.name} ${p.root_path} workspace project`,
      run: () => {
        setProjectId(p.id);
        navigate(`/projects/${encodeURIComponent(p.id)}`);
      },
    }));
    const themeItems: PaletteEntry[] = THEME_OPTIONS.map((t) => ({
      id: `theme:${t.id}`,
      label: `Theme: ${t.label}`,
      meta: t.id === theme ? "Current" : t.subtitle,
      keywords: `theme color ${t.id} ${t.label}`,
      run: () => setTheme(t.id),
    }));
    const workbenchItems: PaletteEntry[] = [
      { id: "wb:explorer", label: "Open Atlas Explorer", meta: "Left sidebar", keywords: "atlas files explorer tree", run: () => selectActivitySection("explorer") },
      { id: "wb:topology", label: "Open Animated Topology", meta: "Right AI dock", keywords: "topology graph flow xyflow", run: () => setRightTab("topology", true) },
      { id: "wb:threads", label: "Open Agent Group Threads", meta: "Right AI dock", keywords: "threads social feed discussion", run: () => setRightTab("threads", true) },
      { id: "wb:ledger", label: "Open Proof Ledger Drawer", meta: "Bottom drawer", keywords: "ledger verify proofs tsv", run: () => setBottomTab("ledger", true) },
      { id: "wb:bottom", label: "Toggle Bottom Drawer", meta: "PTY & Logs", keywords: "toggle bottom drawer pty terminal", run: () => toggleBottomPanel() },
      { id: "wb:right", label: "Toggle Right AI Dock", meta: "AIDE Orchestrator", keywords: "toggle right dock chat voice", run: () => toggleRightPanel() },
    ];
    return [...routeItems, ...projectItems, ...themeItems, ...workbenchItems];
  }, [projects, theme]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries.slice(0, 12);
    return entries.filter((item) => item.keywords.toLowerCase().includes(q)).slice(0, 12);
  }, [entries, query]);

  if (!paletteOpen) return null;

  const runEntry = (entry: PaletteEntry | undefined) => {
    if (!entry) return;
    setState({ paletteOpen: false });
    entry.run();
  };

  return (
    <Modal title="AIDE Command Palette" onClose={() => setState({ paletteOpen: false })}>
      <div className="cmd-palette">
        <div className="field">
          <input
            ref={focusOnMount}
            type="search"
            placeholder="Jump to view, workspace, or action..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIdx(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                runEntry(filtered[activeIdx]);
              }
            }}
          />
        </div>
        <div className="cmd-results" role="listbox">
          {filtered.map((item, idx) => (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={idx === activeIdx}
              className={`cmd-item ${idx === activeIdx ? "active" : ""}`}
              onClick={() => runEntry(item)}
            >
              <span className="row gap-sm">
                <Command size={14} aria-hidden="true" />
                <strong>{item.label}</strong>
              </span>
              <span className="muted small">{item.meta}</span>
            </button>
          ))}
          {filtered.length === 0 ? <div className="empty">No matching commands</div> : null}
        </div>
      </div>
    </Modal>
  );
}
