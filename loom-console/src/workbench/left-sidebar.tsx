import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  Activity, Bot, CheckSquare, Code2, Cpu, FolderGit2, FolderKanban,
  GitBranch, Image as ImageIcon, KeyRound, LayoutDashboard, MessageSquare,
  Pin, Settings, ShieldCheck, SlidersHorizontal, Sparkles, Terminal, Timer,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { setState, useConsoleStore } from "../core/store.ts";
import {
  openDiffTab,
  setBottomTab,
  setRightTab,
  setSessionFilter,
  setWorkbenchState,
  togglePinnedAgent,
  useWorkbenchStore,
  type SessionFilter,
} from "../core/workbench-store.ts";
import { NAV_GROUPS, ROUTES, navigate } from "../routes.ts";
import { Badge, EmptyState } from "../ui/shared.tsx";
import { AtlasExplorerPane } from "./atlas-explorer-pane.tsx";
import { ExtensionsSidebar } from "./extensions-sidebar.tsx";

const ROUTE_ICONS: Record<string, ReactNode> = {
  "/command": <LayoutDashboard size={15} />,
  "/projects": <FolderKanban size={15} />,
  "/approvals": <ShieldCheck size={15} />,
  "/governance": <SlidersHorizontal size={15} />,
  "/orchestrator": <Sparkles size={15} />,
  "/missions": <Cpu size={15} />,
  "/agents": <Bot size={15} />,
  "/tasks": <CheckSquare size={15} />,
  "/messages": <MessageSquare size={15} />,
  "/activity": <Activity size={15} />,
  "/ide": <Code2 size={15} />,
  "/git": <GitBranch size={15} />,
  "/terminal": <Terminal size={15} />,
  "/screenshots": <ImageIcon size={15} />,
  "/credentials": <KeyRound size={15} />,
  "/skills": <FolderGit2 size={15} />,
  "/scheduler": <Timer size={15} />,
  "/settings": <Settings size={15} />,
};

interface AgentRow {
  id: string;
  display_name: string;
  state?: string;
  status?: string;
  role_id?: string | null;
  model?: string;
}

interface ConflictRow {
  path: string;
  status?: string;
}

interface LedgerSummary {
  verified_count?: number;
  stale_count?: number;
  total?: number;
}

function ControlRoomRail({ projectId }: { projectId: string }) {
  const { token, desktopSessionActive } = useConsoleStore();
  const { sessionFilter, pinnedAgentIds } = useWorkbenchStore();
  const [agents, setAgents] = useState<AgentRow[]>([]);

  const load = useCallback(async () => {
    if (!token && !desktopSessionActive) return;
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    try {
      const data = await api.get<AgentRow[]>(`/api/agents${qs}`);
      setAgents(Array.isArray(data) ? data : []);
    } catch {
      setAgents([]);
    }
  }, [projectId, token, desktopSessionActive]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    return agents.filter((ag) => {
      const st = `${ag.state || ""} ${ag.status || ""}`.toLowerCase();
      if (sessionFilter === "pinned") return pinnedAgentIds.includes(ag.id);
      if (sessionFilter === "attention") {
        return st.includes("pause") || st.includes("block") || st.includes("fail") || st.includes("error");
      }
      if (sessionFilter === "working") {
        return st.includes("run") || st.includes("connect") || st.includes("work");
      }
      return true;
    });
  }, [agents, sessionFilter, pinnedAgentIds]);

  const filters: { id: SessionFilter; label: string }[] = [
    { id: "all", label: "All" },
    { id: "attention", label: "Needs Attention" },
    { id: "working", label: "Working" },
    { id: "pinned", label: "Pinned" },
  ];

  return (
    <div className="wb-side-section" aria-label="Control Room Rail">
      <div className="wb-side-head">
        <span>Control Room</span>
        <button type="button" className="btn ghost small" onClick={() => setRightTab("topology", true)}>
          Topology
        </button>
      </div>
      <div className="wb-filter-pills" role="group" aria-label="Agent session filters">
        {filters.map((f) => (
          <button
            key={f.id}
            type="button"
            className={`wb-chip ${sessionFilter === f.id ? "active" : ""}`}
            aria-pressed={sessionFilter === f.id}
            onClick={() => setSessionFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
      </div>
      <div className="wb-session-list">
        {filtered.length === 0 ? (
          <div className="muted small">No sessions match this filter.</div>
        ) : (
          filtered.map((ag) => {
            const pinned = pinnedAgentIds.includes(ag.id);
            const stateLabel = ag.state || ag.status || "idle";
            return (
              <div key={ag.id} className="wb-session-card">
                <div className="row">
                  <strong className="wb-session-name">{ag.display_name}</strong>
                  <span className="spacer" />
                  <button
                    type="button"
                    className={`wb-pin-btn ${pinned ? "pinned" : ""}`}
                    aria-label={pinned ? `Unpin ${ag.display_name}` : `Pin ${ag.display_name}`}
                    aria-pressed={pinned}
                    onClick={() => togglePinnedAgent(ag.id)}
                  >
                    <Pin size={12} />
                  </button>
                </div>
                <div className="row">
                  <span className="muted small">{ag.role_id || "general"}</span>
                  <span className="spacer" />
                  <Badge tone={stateLabel === "connected" || stateLabel === "running" ? "good" : "muted"}>
                    {stateLabel}
                  </Badge>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

function GitQuickPane({ projectId }: { projectId: string }) {
  const { token, desktopSessionActive } = useConsoleStore();
  const [diffText, setDiffText] = useState("");
  const [conflicts, setConflicts] = useState<ConflictRow[]>([]);

  useEffect(() => {
    if (!projectId || (!token && !desktopSessionActive)) return;
    const pid = encodeURIComponent(projectId);
    void Promise.all([
      api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`).catch(() => ({ diff: "" })),
      api.get<{ conflicts?: ConflictRow[] }>(`/api/projects/${pid}/git/conflicts`).catch(() => ({ conflicts: [] })),
    ]).then(([df, cf]) => {
      setDiffText(df?.diff || "");
      setConflicts(Array.isArray(cf?.conflicts) ? cf.conflicts : []);
    });
  }, [projectId, token, desktopSessionActive]);

  if (!projectId) {
    return <EmptyState title="Select a project" how="Choose a workspace to inspect git diffs and conflicts." />;
  }

  return (
    <div className="wb-side-section" aria-label="Git Quick Panel">
      <div className="wb-side-head">
        <span>Git &amp; Diffs</span>
        <Badge tone={conflicts.length > 0 ? "bad" : "good"}>{conflicts.length} conflict(s)</Badge>
      </div>
      <div className="stack gap-sm">
        <button
          type="button"
          className="btn small"
          onClick={() =>
            openDiffTab(`${projectId}-diff.patch`, "Workspace Diff", "", diffText || "// Clean working tree")
          }
        >
          Open Diff in Editor
        </button>
        <button type="button" className="btn ghost small" onClick={() => navigate("/git")}>
          Open Git Workbench
        </button>
        {conflicts.length > 0 ? (
          <div className="stack gap-sm">
            {conflicts.map((c) => (
              <div key={c.path} className="wb-session-card">
                <span className="mono small">{c.path}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="muted small">{diffText ? `${diffText.split("\n").length} diff line(s)` : "Working tree clean."}</div>
        )}
      </div>
    </div>
  );
}

function QualityQuickPane({ projectId }: { projectId: string }) {
  const { token, desktopSessionActive } = useConsoleStore();
  const [ledger, setLedger] = useState<LedgerSummary | null>(null);

  useEffect(() => {
    if (!projectId || (!token && !desktopSessionActive)) return;
    void api
      .get<LedgerSummary>(`/api/projects/${encodeURIComponent(projectId)}/ledger`)
      .then((res) => setLedger(res))
      .catch(() => setLedger(null));
  }, [projectId, token, desktopSessionActive]);

  return (
    <div className="wb-side-section" aria-label="Quality and Proof Ledger Summary">
      <div className="wb-side-head">
        <span>Proof Ledger</span>
        <Badge tone={(ledger?.stale_count || 0) > 0 ? "warn" : "good"}>
          {ledger ? `${ledger.verified_count ?? 0} ok` : "n/a"}
        </Badge>
      </div>
      <div className="stack gap-sm">
        <div className="wb-session-card">
          <div className="row">
            <span className="muted small">Verified proofs</span>
            <span className="spacer" />
            <strong>{ledger?.verified_count ?? 0}</strong>
          </div>
          <div className="row">
            <span className="muted small">Stale proofs</span>
            <span className="spacer" />
            <strong>{ledger?.stale_count ?? 0}</strong>
          </div>
        </div>
        <button type="button" className="btn small" onClick={() => setBottomTab("ledger", true)}>
          Open Proof Ledger Drawer
        </button>
        <button type="button" className="btn ghost small" onClick={() => setBottomTab("problems", true)}>
          View Stale Problems
        </button>
      </div>
    </div>
  );
}

export function LeftSidebar({ activePath }: { activePath: string }) {
  const store = useConsoleStore();
  const { activitySection, leftOpen } = useWorkbenchStore();
  const [extensionsOpen, setExtensionsOpen] = useState(false);
  const activeProject = store.projects.find((p) => p.id === store.projectId);

  useEffect(() => {
    const onOpenExtensions = () => {
      setExtensionsOpen(true);
      setWorkbenchState({ leftOpen: true });
    };
    window.addEventListener("loom:open-extensions-sidebar", onOpenExtensions);
    return () => window.removeEventListener("loom:open-extensions-sidebar", onOpenExtensions);
  }, []);

  useEffect(() => {
    setExtensionsOpen(false);
  }, [activitySection]);

  return (
    <aside
      className={`sidebar wb-left-sidebar glass ${store.navOpen ? "open" : ""} ${leftOpen ? "" : "wb-collapsed"}`}
      aria-label="Primary"
    >
      {extensionsOpen ? (
        <div className="wb-side-section" aria-label="Extensions Panel">
          <div className="wb-filter-pills" role="tablist" aria-label="Sidebar view">
            <button
              type="button"
              role="tab"
              aria-selected={false}
              className="wb-chip"
              onClick={() => {
                setExtensionsOpen(false);
                setWorkbenchState({ activitySection: "explorer", leftOpen: true });
              }}
            >
              Explorer
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={true}
              className="wb-chip active"
            >
              Extensions
            </button>
          </div>
          <ExtensionsSidebar />
        </div>
      ) : null}

      {!extensionsOpen && activitySection === "control" ? (
        <nav className="nav">
          {NAV_GROUPS.map((group) => {
            const groupRoutes = ROUTES.filter((r) => r.nav && r.group === group.id);
            if (groupRoutes.length === 0) return null;
            return (
              <div key={group.id} className="nav-group">
                <div className="nav-group-label">{group.label}</div>
                {groupRoutes.map((r) => (
                  <a
                    key={r.path}
                    href={`#${r.path}`}
                    title={r.label}
                    className={activePath === r.path ? "active" : ""}
                    onClick={() => setState({ navOpen: false })}
                  >
                    {ROUTE_ICONS[r.path] || null}
                    <span>{r.label}</span>
                  </a>
                ))}
              </div>
            );
          })}
        </nav>
      ) : null}

      {!extensionsOpen && activitySection === "explorer" ? (
        <AtlasExplorerPane
          projectId={store.projectId}
          projectName={activeProject?.name}
          rootPath={activeProject?.root_path}
        />
      ) : null}

      {!extensionsOpen && activitySection === "agents" ? (
        <ControlRoomRail projectId={store.projectId} />
      ) : null}

      {!extensionsOpen && activitySection === "git" ? (
        <GitQuickPane projectId={store.projectId} />
      ) : null}

      {!extensionsOpen && activitySection === "quality" ? (
        <QualityQuickPane projectId={store.projectId} />
      ) : null}

      {!extensionsOpen && activitySection === "tools" ? (
        <div className="wb-side-section" aria-label="Governance and Tools">
          <div className="wb-side-head"><span>All Surfaces</span></div>
          <nav className="nav">
            {ROUTES.map((r) => (
              <a
                key={r.path}
                href={`#${r.path}`}
                className={activePath === r.path ? "active" : ""}
                onClick={() => setState({ navOpen: false })}
              >
                {ROUTE_ICONS[r.path] || null}
                <span>{r.label}</span>
              </a>
            ))}
          </nav>
        </div>
      ) : null}
    </aside>
  );
}
