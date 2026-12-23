import { useEffect, useMemo, useState } from "react";
import { Check, RotateCcw, Save } from "lucide-react";
import { api } from "../core/api-client.ts";
import { THEME_OPTIONS, pushToast, setTheme, useConsoleStore } from "../core/store.ts";
import { Card, EmptyState, LoadingState } from "../ui/shared.tsx";

interface SettingsPayload {
  values: Record<string, unknown>;
  ranges: Record<string, [number, number]>;
}

const SETTING_GROUPS: { id: string; title: string; keys: string[] }[] = [
  {
    id: "execution",
    title: "Execution & Concurrency",
    keys: ["orchestrator_model", "max_parallel_runs", "max_agents_per_project", "review_enabled"],
  },
  {
    id: "timeouts",
    title: "Timeouts & Backoff",
    keys: [
      "run_timeout_seconds",
      "run_lease_seconds",
      "inference_timeout_seconds",
      "heartbeat_timeout_seconds",
      "ide_claim_timeout_seconds",
      "retry_backoff_seconds",
      "platform_backoff_seconds",
      "platform_backoff_max_seconds",
    ],
  },
  {
    id: "planning",
    title: "Planning & Governance",
    keys: ["max_task_attempts", "max_plan_tasks", "max_replans", "approval_timeout_hours"],
  },
];

function formatSettingLabel(key: string): string {
  return key
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function SettingsView({ embedded = false }: { embedded?: boolean }) {
  const { theme } = useConsoleStore();
  const [saved, setSaved] = useState<Record<string, unknown>>({});
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [ranges, setRanges] = useState<Record<string, [number, number]>>({});
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .get<SettingsPayload>("/api/settings")
      .then((d) => {
        const vals = d?.values && typeof d.values === "object" ? d.values : {};
        setSaved(vals);
        setDraft(vals);
        setRanges(d?.ranges || {});
      })
      .catch(() => {
        setSaved({});
        setDraft({});
      })
      .finally(() => setLoading(false));
  }, []);

  const dirtyKeys = useMemo(
    () => Object.keys(draft).filter((k) => draft[k] !== saved[k]),
    [draft, saved],
  );

  const saveChanges = async () => {
    if (dirtyKeys.length === 0) return;
    setSaving(true);
    try {
      const changes: Record<string, unknown> = {};
      dirtyKeys.forEach((k) => {
        changes[k] = draft[k];
      });
      const res = await api.patch<SettingsPayload>("/api/settings", changes);
      const vals = res?.values || draft;
      setSaved(vals);
      setDraft(vals);
      pushToast(`Saved ${dirtyKeys.length} setting(s)`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to save settings", "bad");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <LoadingState label="Loading Settings..." />;

  const query = filter.trim().toLowerCase();
  const allKeys = Object.keys(draft);
  const categorized = new Set(SETTING_GROUPS.flatMap((g) => g.keys));
  const extraKeys = allKeys.filter((k) => !categorized.has(k));
  const groups = extraKeys.length
    ? [...SETTING_GROUPS, { id: "other", title: "Additional Settings", keys: extraKeys }]
    : SETTING_GROUPS;

  const visibleGroups = groups
    .map((g) => ({
      ...g,
      keys: g.keys.filter(
        (k) => k in draft && (!query || k.toLowerCase().includes(query) || formatSettingLabel(k).toLowerCase().includes(query)),
      ),
    }))
    .filter((g) => g.keys.length > 0);

  return (
    <div className="stack section-gap">
      {!embedded ? (
        <div className="view-head">
          <div>
            <h1>Settings</h1>
            <p className="muted small">AIDE curated color themes and runtime platform configuration.</p>
          </div>
        </div>
      ) : null}

      <Card
        title="Appearance & Themes"
        sub={`${THEME_OPTIONS.length} curated themes across Control Plane and IDE Workbench`}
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
        sub={dirtyKeys.length > 0 ? `${dirtyKeys.length} unsaved change(s)` : `${allKeys.length} runtime setting(s)`}
        actions={
          <div className="row">
            <input
              type="search"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter settings..."
              aria-label="Filter platform settings"
            />
            {dirtyKeys.length > 0 ? (
              <button
                type="button"
                className="btn ghost small"
                onClick={() => setDraft(saved)}
                disabled={saving}
              >
                <RotateCcw size={13} /> Reset
              </button>
            ) : null}
            <button
              type="button"
              className="btn primary small"
              onClick={() => void saveChanges()}
              disabled={saving || dirtyKeys.length === 0}
            >
              <Save size={13} /> {saving ? "Saving..." : "Save changes"}
            </button>
          </div>
        }
      >
        {visibleGroups.length === 0 ? (
          <EmptyState title="No matching settings" />
        ) : (
          <div className="stack">
            {visibleGroups.map((group) => (
              <div key={group.id} className="stack">
                <h3 className="muted small">{group.title}</h3>
                <div className="grid cols-2">
                  {group.keys.map((k) => {
                    const val = draft[k];
                    const range = ranges[k];
                    const isDirty = draft[k] !== saved[k];
                    const isBool = typeof saved[k] === "boolean";
                    const isNum = typeof saved[k] === "number";

                    return (
                      <label key={k} className={`setting-row ${isDirty ? "dirty" : ""}`}>
                        <div className="grow">
                          <div className="title">{formatSettingLabel(k)}</div>
                          <div className="meta entity-id">
                            {k}
                            {range ? ` · [${range[0]}..${range[1]}]` : ""}
                          </div>
                        </div>
                        <div className="setting-control">
                          {isBool ? (
                            <input
                              type="checkbox"
                              className="switch"
                              checked={Boolean(val)}
                              onChange={(e) => setDraft({ ...draft, [k]: e.target.checked })}
                            />
                          ) : isNum ? (
                            <input
                              type="number"
                              className="setting-input"
                              min={range?.[0]}
                              max={range?.[1]}
                              value={Number(val ?? 0)}
                              onChange={(e) => {
                                const parsed = Number(e.target.value);
                                if (!Number.isNaN(parsed)) {
                                  setDraft({ ...draft, [k]: parsed });
                                }
                              }}
                            />
                          ) : (
                            <input
                              type="text"
                              className="setting-input wide"
                              value={String(val ?? "")}
                              onChange={(e) => setDraft({ ...draft, [k]: e.target.value })}
                            />
                          )}
                        </div>
                      </label>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
