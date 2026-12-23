import { useState, type ReactNode } from "react";
import { Code2, GitCompare, LayoutGrid, Plus, X } from "lucide-react";
import { ROUTES, navigate } from "../routes.ts";
import {
  closeWorkbenchTab,
  setActiveWorkbenchTab,
  updateFileTabContent,
  useWorkbenchStore,
  type WorkbenchTab,
} from "../core/workbench-store.ts";
import { MonacoCodePane, MonacoDiffPane } from "../ui/monaco-code-pane.tsx";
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
  const { tabs, activeTabId } = useWorkbenchStore();
  const [pickerOpen, setPickerOpen] = useState(false);

  const activateTab = (tab: WorkbenchTab) => {
    setActiveWorkbenchTab(tab.id);
    if (tab.kind === "route" && tab.path !== activePath) {
      const target = tab.param ? `${tab.path}/${encodeURIComponent(tab.param)}` : tab.path;
      navigate(target);
    }
  };

  return (
    <div className="wb-center">
      <div className="wb-tab-bar" role="tablist" aria-label="Open workbench tabs">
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
                  {tab.dirty ? <span className="wb-tab-dirty" aria-label="unsaved">*</span> : null}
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
            <div className="wb-route-picker" role="menu" aria-label="All AIDE views">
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

      <main id="main" className="wb-main" tabIndex={-1}>
        {renderRoute ? (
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
                  <div className="stack gap-sm">
                    <div className="row">
                      <span className="mono small">{tab.path}</span>
                      <Badge tone={tab.readOnly ? "muted" : "info"}>
                        {tab.readOnly ? "Read-only" : "Editable"}
                      </Badge>
                      {tab.source ? <Badge tone="info">{tab.source}</Badge> : null}
                    </div>
                    <MonacoCodePane
                      path={tab.path}
                      value={tab.content ?? ""}
                      readOnly={tab.readOnly ?? true}
                      height="calc(100vh - 210px)"
                      onChange={(next) => updateFileTabContent(tab.id, next)}
                    />
                  </div>
                ) : (
                  <div className="stack gap-sm">
                    <div className="row">
                      <span className="mono small">{tab.path}</span>
                      <Badge tone="violet">Diff</Badge>
                    </div>
                    <MonacoDiffPane
                      path={tab.path}
                      original={tab.original ?? ""}
                      modified={tab.modified ?? ""}
                      height="calc(100vh - 210px)"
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
                      <MonacoCodePane
                        path={tab.path}
                        value={tab.content ?? ""}
                        readOnly={tab.readOnly ?? true}
                        onChange={(next) => updateFileTabContent(tab.id, next)}
                      />
                    ) : (
                      <MonacoDiffPane
                        path={tab.path}
                        original={tab.original ?? ""}
                        modified={tab.modified ?? ""}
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
