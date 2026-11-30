import { useEffect, useState } from "react";
import { Check, Palette } from "lucide-react";
import { api } from "../core/api-client.ts";
import { THEME_OPTIONS, pushToast, setTheme, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, LoadingState } from "../ui/shared.tsx";

export function SettingsView() {
  const { theme } = useConsoleStore();
  const [settingsMap, setSettingsMap] = useState<Record<string, unknown>>({});
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<Record<string, unknown>>("/api/settings")
      .then((d) => setSettingsMap(d || {}))
      .catch(() => setSettingsMap({}))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState label="Loading Settings..." />;
  const entries = Object.entries(settingsMap).filter(([k]) =>
    !filter.trim() || k.toLowerCase().includes(filter.trim().toLowerCase()),
  );

  return (
    <div className="stack section-gap">
      <div>
        <h1>Settings</h1>
        <p className="muted small">Symmetrical themes, workspace defaults, and platform configuration.</p>
      </div>

      <Card
        title="Appearance & Themes"
        sub="Select a symmetrical color system across Control Plane and IDE Workbench"
        actions={<Badge tone="violet"><Palette size={12} /> {theme}</Badge>}
      >
        <div className="theme-grid">
          {THEME_OPTIONS.map((opt) => {
            const active = theme === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                data-preview-theme={opt.id}
                className={`theme-preview ${active ? "active" : ""}`}
                onClick={() => {
                  setTheme(opt.id);
                  pushToast(`Theme switched to ${opt.label}`, "good");
                }}
              >
                <div className="row">
                  <strong>{opt.label}</strong>
                  <span className="spacer" />
                  {active ? <Check size={14} /> : null}
                </div>
                <span className="muted small">{opt.subtitle}</span>
                <div className="theme-swatches" aria-hidden="true">
                  <span className="sw-bg0" />
                  <span className="sw-bg2" />
                  <span className="sw-acc" />
                  <span className="sw-txt" />
                </div>
              </button>
            );
          })}
        </div>
      </Card>

      <Card
        title="Platform Configuration"
        sub={`${entries.length} setting(s)`}
        actions={
          <input
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter settings..."
            aria-label="Filter platform settings"
          />
        }
      >
        {entries.length === 0 ? (
          <EmptyState title="No matching settings" />
        ) : (
          <div className="grid cols-2">
            {entries.map(([k, v]) => (
              <div key={k} className="item">
                <div className="grow">
                  <div className="title">{k}</div>
                  <div className="meta entity-id">{String(v)}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
