import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ChevronRight,
  Code2,
  GitCompare,
  LayoutGrid,
  Lock,
  Pencil,
  Plus,
  Save,
  X,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { isDesktopApp, workspaceWriteFile } from "../core/desktop-bridge.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import {
  closeWorkbenchTab,
  markFileTabSaved,
  openFileAndNavigateBack,
  openFileAndNavigateForward,
  setActiveWorkbenchTab,
  setEditorCursor,
  setSplitDiffPath,
  toggleFileTabReadOnly,
  updateFileTabContent,
  useWorkbenchStore,
  type WorkbenchTab,
} from "../core/workbench-store.ts";
import { ROUTES, navigate } from "../routes.ts";
import { MonacoCodePane, MonacoDiffPane, detectLanguage } from "../ui/monaco-code-pane.tsx";
import { Badge } from "../ui/shared.tsx";

export interface CenterWorkbenchProps {
  activePath: string;
  children: ReactNode;
  renderRoute?: (path: string, param?: string) => ReactNode;
}

function tabIcon(kind: WorkbenchTab["kind"]): ReactNode {
  if (kind === "file") return <Code2 size={12} aria-hidden="true" />;
  if (kind === "diff") return <GitCompare size={12} aria-hidden="true" />;
  return <LayoutGrid size={12} aria-hidden="true" />;
}

export function CenterWorkbench({ activePath, children, renderRoute }: CenterWorkbenchProps) {
  const { projectId, projects, theme } = useConsoleStore();
  const {
    tabs,
    activeTabId,
    localWorkspaceRoot,
    localWorkspaceName,
    editorCursor,
    splitDiffPath,
    fileNavHistory,
    fileNavIndex,
    revealRequest,
  } = useWorkbenchStore();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);

  const activeProject = projects.find((p) => p.id === projectId);
  const workspaceLabel = localWorkspaceName || activeProject?.name || "workspace";
  const activeTab = tabs.find((t) => t.id === activeTabId) || tabs[0];
  const monacoTheme: "vs-dark" | "vs" = theme === "light" || theme === "serenity" ? "vs" : "vs-dark";

  const saveTab = useCallback(async (tab: WorkbenchTab | undefined) => {
    if (!tab || tab.kind !== "file" || tab.readOnly) return;
    const content = tab.content ?? "";
    setSavingId(tab.id);
    try {
      if (tab.source === "local" && isDesktopApp() && localWorkspaceRoot) {
        await workspaceWriteFile(localWorkspaceRoot, tab.path, content);
      } else if (projectId) {
        await api.put(`/api/projects/${encodeURIComponent(projectId)}/files/content`, {
          path: tab.path,
          content,
        });
      } else {
        throw new Error("No active workspace available to save file.");
      }
      markFileTabSaved(tab.id, content);
      pushToast(`Saved ${tab.title}`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Failed to save ${tab.title}`, "bad");
    } finally {
      setSavingId(null);
    }
  }, [localWorkspaceRoot, projectId]);

  useEffect(() => {
    const onSave = () => {
      if (activeTab && activeTab.kind === "file" && !activeTab.readOnly) {
        void saveTab(activeTab);
      }
    };
    window.addEventListener("aide:save-active-tab", onSave);
    return () => window.removeEventListener("aide:save-active-tab", onSave);
  }, [activeTab, saveTab]);

  const activateTab = (tab: WorkbenchTab) => {
    setActiveWorkbenchTab(tab.id);
    if (tab.kind === "route" && tab.path !== activePath) {
      const target = tab.param ? `${tab.path}/${encodeURIComponent(tab.param)}` : tab.path;
      navigate(target);
    }
  };

  const renderFileBreadcrumbs = (tab: WorkbenchTab) => {
    const segments = tab.path.split("/").filter(Boolean);
    const lang = tab.language || detectLanguage(tab.path);
    const isDiffMode = splitDiffPath === tab.path;
    const isSaving = savingId === tab.id;
    return (
      <div className="wb-breadcrumbs" aria-label="Editor breadcrumbs">
        <div className="wb-breadcrumb-trail">
          <span className="wb-breadcrumb-seg wb-breadcrumb-root">{workspaceLabel}</span>
          {segments.map((seg, idx) => (
            <span key={`${seg}-${idx}`} className="wb-breadcrumb-node">
              <ChevronRight size={11} aria-hidden="true" />
              <span className={idx === segments.length - 1 ? "wb-breadcrumb-seg active" : "wb-breadcrumb-seg"}>
                {seg}
              </span>
            </span>
          ))}
        </div>
        <div className="wb-breadcrumb-actions">
          {tab.dirty ? (
            <button
              type="button"
              className="wb-bc-save-btn"
              disabled={isSaving}
              onClick={() => void saveTab(tab)}
              aria-label={`Save ${tab.title}`}
            >
              <Save size={11} aria-hidden="true" />
              <span>{isSaving ? "Saving..." : "Save (Ctrl+S)"}</span>
            </button>
          ) : null}
          <span className="wb-bc-meta mono">
            Ln {editorCursor.line}, Col {editorCursor.col}
          </span>
          <Badge tone="muted">{lang}</Badge>
          <button
            type="button"
            className={`wb-bc-mode-btn ${tab.readOnly ? "locked" : "editable"}`}
            aria-label={tab.readOnly ? "Switch to editable mode" : "Switch to read-only mode"}
            onClick={() => toggleFileTabReadOnly(tab.id)}
          >
            {tab.readOnly ? <Lock size={10} aria-hidden="true" /> : <Pencil size={10} aria-hidden="true" />}
            <span>{tab.readOnly ? "Read-only" : "Editable"}</span>
          </button>
          {tab.source ? <Badge tone="info">{tab.source}</Badge> : null}
          <button
            type="button"
            className={`wb-bc-mode-btn ${isDiffMode ? "active" : ""}`}
            aria-label={isDiffMode ? "Close unsaved diff view" : "Compare unsaved changes"}
            onClick={() => setSplitDiffPath(isDiffMode ? null : tab.path)}
          >
            <GitCompare size={10} aria-hidden="true" />
            <span>Diff</span>
          </button>
        </div>
      </div>
    );
  };

  const renderFileEditor = (tab: WorkbenchTab) => {
    const isDiffMode = splitDiffPath === tab.path;
    const isReadOnly = Boolean(tab.readOnly);
    return (
      <div className="wb-editor-shell">
        {renderFileBreadcrumbs(tab)}
        <div className="wb-monaco-flex">
          {isDiffMode ? (
            <MonacoDiffPane
              path={tab.path}
              original={tab.savedContent ?? ""}
              modified={tab.content ?? ""}
              height="calc(100vh - 166px)"
              theme={monacoTheme}
            />
          ) : (
            <MonacoCodePane
              path={tab.path}
              value={tab.content ?? ""}
              language={tab.language}
              readOnly={isReadOnly}
              height="calc(100vh - 166px)"
              theme={monacoTheme}
              revealLine={revealRequest?.path === tab.path ? revealRequest.line : undefined}
              revealNonce={revealRequest?.path === tab.path ? revealRequest.nonce : undefined}
              onChange={(next) => updateFileTabContent(tab.id, next)}
              onCursorChange={setEditorCursor}
              onSaveShortcut={() => void saveTab(tab)}
            />
          )}
        </div>
      </div>
    );
  };

  const canGoBack = fileNavIndex > 0;
  const canGoForward = fileNavIndex < fileNavHistory.length - 1;
  const activeIsFile = activeTab?.kind === "file";

  return (
    <div className="wb-center">
      <div className="wb-tab-bar" role="tablist" aria-label="Open workbench tabs">
        <div className="wb-tab-nav-group">
          <button
            type="button"
            className="wb-tab-icon-btn"
            aria-label="Go back"
            title="Navigate Back"
            disabled={!canGoBack}
            onClick={openFileAndNavigateBack}
          >
            <ArrowLeft size={13} />
          </button>
          <button
            type="button"
            className="wb-tab-icon-btn"
            aria-label="Go forward"
            title="Navigate Forward"
            disabled={!canGoForward}
            onClick={openFileAndNavigateForward}
          >
            <ArrowRight size={13} />
          </button>
        </div>

        <div className="wb-tab-scroll">
          {tabs.map((tab) => {
            const active = tab.id === activeTabId;
            return (
              <div
                key={tab.id}
                className={`wb-tab ${active ? "active" : ""}`}
                data-tab-kind={tab.kind}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className="wb-tab-btn"
                  title={tab.path}
                  onClick={() => activateTab(tab)}
                >
                  {tabIcon(tab.kind)}
                  <span className="wb-tab-title">{tab.title}</span>
                  {tab.dirty ? <span className="wb-tab-dirty-dot" aria-label="unsaved" /> : null}
                </button>
                {tabs.length > 1 ? (
                  <button
                    type="button"
                    className="wb-tab-close"
                    aria-label={`Close ${tab.title}`}
                    onClick={() => closeWorkbenchTab(tab.id)}
                  >
                    <X size={11} />
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>

        <div className="wb-tab-actions">
          {activeIsFile ? (
            <>
              <button
                type="button"
                className={`wb-tab-icon-btn ${activeTab.dirty ? "dirty" : ""}`}
                aria-label="Save active file"
                title="Save (Ctrl+S)"
                disabled={!activeTab.dirty || Boolean(activeTab.readOnly) || savingId === activeTab.id}
                onClick={() => void saveTab(activeTab)}
              >
                <Save size={13} />
              </button>
              <button
                type="button"
                className={`wb-tab-icon-btn ${splitDiffPath === activeTab.path ? "active" : ""}`}
                aria-label="Toggle split diff"
                title="Toggle Unsaved Diff"
                onClick={() =>
                  setSplitDiffPath(splitDiffPath === activeTab.path ? null : activeTab.path)
                }
              >
                <GitCompare size={13} />
              </button>
            </>
          ) : null}
          <button
            type="button"
            className="wb-tab-add"
            aria-label="Open route tab"
            aria-expanded={pickerOpen}
            onClick={() => setPickerOpen((v) => !v)}
          >
            <Plus size={14} />
          </button>
          {pickerOpen ? (
            <div className="wb-route-picker" role="menu" aria-label="All Loom views">
              {ROUTES.map((r) => (
                <button
                  key={r.path}
                  type="button"
                  role="menuitem"
                  className="wb-route-picker-item"
                  onClick={() => {
                    setPickerOpen(false);
                    navigate(r.path);
                  }}
                >
                  <span>{r.label}</span>
                  <span className="muted small mono">{r.path}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      </div>

      <main
        id="main"
        className={`wb-main ${activeTab?.kind === "file" || activeTab?.kind === "diff" ? "wb-main-flush" : ""}`}
        tabIndex={-1}
      >
        {tabs.length === 0 ? (
          <div className="empty" aria-label="Empty editor stage">
            <strong>Loom IDE</strong>
            <span className="how">
              No editors open. Press Ctrl+Shift+P for commands, Ctrl+, for settings, or pick an action below.
            </span>
            <div className="row wrap">
              <button type="button" className="btn small" onClick={() => navigate("/ide")}>
                Open Workspace
              </button>
              <button
                type="button"
                className="btn small"
                onClick={() => window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category: "editor" } }))}
              >
                Settings (Ctrl+,)
              </button>
              <button
                type="button"
                className="btn small ghost"
                onClick={() => window.dispatchEvent(new CustomEvent("loom:open-extensions-sidebar"))}
              >
                Extensions
              </button>
            </div>
          </div>
        ) : renderRoute ? (
          tabs.map((tab) => {
            const visible = tab.id === activeTabId;
            return (
              <div
                key={tab.id}
                className={`wb-keep-alive-pane ${visible ? "active" : "wb-pane-hidden"}`}
                aria-hidden={!visible}
                data-pane-id={tab.id}
              >
                {tab.kind === "route" ? (
                  renderRoute(tab.path, tab.param)
                ) : tab.kind === "file" ? (
                  renderFileEditor(tab)
                ) : (
                  <div className="wb-editor-shell">
                    <div className="wb-breadcrumbs" aria-label="Diff breadcrumbs">
                      <div className="wb-breadcrumb-trail">
                        <span className="wb-breadcrumb-seg active">{tab.path}</span>
                      </div>
                      <Badge tone="violet">Diff</Badge>
                    </div>
                    <MonacoDiffPane
                      path={tab.path}
                      original={tab.original ?? ""}
                      modified={tab.modified ?? ""}
                      height="calc(100vh - 166px)"
                      theme={monacoTheme}
                    />
                  </div>
                )}
              </div>
            );
          })
        ) : (
          <>
            {tabs
              .filter((t) => t.kind !== "route")
              .map((tab) => {
                const visible = tab.id === activeTabId;
                return (
                  <div
                    key={tab.id}
                    className={`wb-keep-alive-pane ${visible ? "active" : "wb-pane-hidden"}`}
                    aria-hidden={!visible}
                  >
                    {tab.kind === "file" ? (
                      renderFileEditor(tab)
                    ) : (
                      <MonacoDiffPane
                        path={tab.path}
                        original={tab.original ?? ""}
                        modified={tab.modified ?? ""}
                        theme={monacoTheme}
                      />
                    )}
                  </div>
                );
              })}
            <div className={activeTabId.startsWith("route:") ? "wb-keep-alive-pane active" : "wb-pane-hidden"}>
              {children}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
