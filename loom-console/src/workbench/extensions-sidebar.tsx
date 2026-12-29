import { useMemo, useState } from "react";
import { CheckCircle2, Package, Search, Trash2 } from "lucide-react";
import { pushToast } from "../core/store.ts";
import { Badge } from "../ui/shared.tsx";
import {
  CURATED_OFFLINE_EXTENSIONS,
  INSTALLED_EXTENSIONS_KEY,
  classifyLicense,
  type ExtensionEntry,
  type InstalledExtensionRecord,
} from "../views/extensions-drawer.tsx";

function readInstalled(): InstalledExtensionRecord[] {
  try {
    const raw = window.localStorage.getItem(INSTALLED_EXTENSIONS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? (parsed as InstalledExtensionRecord[]) : [];
  } catch {
    return [];
  }
}

function writeInstalled(records: InstalledExtensionRecord[]): void {
  try {
    window.localStorage.setItem(INSTALLED_EXTENSIONS_KEY, JSON.stringify(records));
  } catch {
    pushToast("Unable to persist extension metadata", "bad");
  }
}

export function ExtensionsSidebar({
  selectedId,
  onSelect,
}: {
  selectedId?: string;
  onSelect?: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [installed, setInstalled] = useState<InstalledExtensionRecord[]>(() => readInstalled());

  const installedIds = useMemo(() => new Set(installed.map((item) => item.id)), [installed]);

  const items = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return CURATED_OFFLINE_EXTENSIONS;
    return CURATED_OFFLINE_EXTENSIONS.filter((ext) =>
      `${ext.displayName} ${ext.name} ${ext.namespace} ${ext.description}`.toLowerCase().includes(needle),
    );
  }, [query]);

  const toggleInstall = (ext: ExtensionEntry) => {
    const exists = installedIds.has(ext.id);
    const next = exists
      ? installed.filter((item) => item.id !== ext.id)
      : [
          ...installed,
          {
            id: ext.id,
            name: ext.name,
            namespace: ext.namespace,
            version: ext.version,
            license: ext.license,
            installedAt: new Date().toISOString(),
          },
        ];
    setInstalled(next);
    writeInstalled(next);
    pushToast(
      exists ? `Removed ${ext.displayName}` : `Installed ${ext.displayName}`,
      exists ? "info" : "good",
    );
  };

  const openDetails = (id: string) => {
    if (onSelect) {
      onSelect(id);
      return;
    }
    window.location.hash = `#/extensions/${encodeURIComponent(id)}`;
  };

  return (
    <section className="ext-sb-root" aria-label="Extensions Sidebar">
      <div className="ext-sb-head">
        <h3 className="ext-sb-title">Extensions</h3>
        <Badge tone="muted">{installed.length} installed</Badge>
      </div>
      <form className="ext-sb-search-form" onSubmit={(e) => e.preventDefault()}>
        <div className="ext-sb-search-wrap">
          <Search size={12} className="ext-sb-search-icon" aria-hidden="true" />
          <input
            type="search"
            className="ext-sb-search-input"
            aria-label="Filter extensions"
            placeholder="Search extensions..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </form>
      <div className="ext-sb-list" role="list">
        {items.length === 0 ? (
          <div className="empty">
            <div>No extensions match</div>
          </div>
        ) : (
          items.map((ext) => {
            const isInstalled = installedIds.has(ext.id);
            const licenseStatus = classifyLicense(ext.license);
            const isSelected = selectedId === ext.id;
            return (
              <div
                key={ext.id}
                role="listitem"
                className={`ext-sb-item ${isSelected ? "selected" : ""}`}
                onClick={() => openDetails(ext.id)}
              >
                <div className="ext-sb-item-top">
                  <span className="ext-sb-item-name">{ext.displayName}</span>
                  <Package size={12} aria-hidden="true" />
                </div>
                <span className="ext-sb-item-desc">{ext.description}</span>
                <div className="ext-sb-item-meta">
                  <span>{ext.namespace} / v{ext.version}</span>
                  <Badge tone={licenseStatus === "approved" ? "good" : "warn"}>{ext.license}</Badge>
                </div>
                <div className="row end">
                  <button
                    type="button"
                    className={`btn small ${isInstalled ? "danger-outline" : "primary"}`}
                    aria-pressed={isInstalled}
                    onClick={(e) => {
                      e.stopPropagation();
                      toggleInstall(ext);
                    }}
                  >
                    {isInstalled ? (
                      <>
                        <Trash2 size={11} aria-hidden="true" />
                        <span>Uninstall</span>
                      </>
                    ) : (
                      <>
                        <CheckCircle2 size={11} aria-hidden="true" />
                        <span>Install</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
      <div className="ext-sb-footer">
        <span>{items.length} available</span>
        <a className="ext-access-link" href="#/extensions">Browse all</a>
      </div>
    </section>
  );
}
