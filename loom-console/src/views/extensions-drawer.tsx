import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  CheckCircle2, Copy, Download, ExternalLink, KeyRound, Package, Plug, Search,
  ShieldAlert, ShieldCheck, Trash2,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum } from "../core/format.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card } from "../ui/shared.tsx";

export const INSTALLED_EXTENSIONS_KEY = "aide_installed_extensions";
export const OPEN_VSX_SEARCH_ENDPOINT = "https://open-vsx.org/api/-/search";
export const POLICY_GATE_NOTE =
  "Sandboxed manifest/theme/skill only; no host shell or external LSP/DAP bridge per ADR-011";
export const MCP_ENDPOINT_URL = "http://127.0.0.1:7061/mcp/";

const FETCH_TIMEOUT_MS = 5000;
const PLUGIN_NAME_RE = /^[a-z0-9]+(?:[-_.][a-z0-9]+)*$/;
const SHA256_HEX_RE = /^[0-9a-fA-F]{64}$/;
const REJECTED_SIGNATURES = new Set(["", "none", "null", "unsigned"]);

export const APPROVED_LICENSES = new Set([
  "mit", "mit-0", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "0bsd",
  "zlib", "unlicense", "cc0-1.0", "psf-2.0", "python-2.0", "postgresql", "hpnd",
  "mpl-2.0", "lgpl-3.0-only", "lgpl-3.0-or-later",
]);

export interface ExtensionEntry {
  id: string;
  name: string;
  displayName: string;
  namespace: string;
  version: string;
  license: string;
  downloadCount: number;
  description: string;
  source: "open-vsx" | "curated";
}

export interface InstalledExtensionRecord {
  id: string;
  name: string;
  namespace: string;
  version: string;
  license: string;
  installedAt: string;
}

export interface PluginManifestPayload {
  name: string;
  version: string;
  license: string;
  skills: string[];
  roles: string[];
  checksum_sha256: string;
  signature: string;
}

export const CURATED_OFFLINE_EXTENSIONS: ExtensionEntry[] = [
  {
    id: "aide.theme-dark-dimmed",
    name: "theme-dark-dimmed",
    displayName: "AIDE Dark Dimmed Theme",
    namespace: "aide",
    version: "1.2.0",
    license: "MIT",
    downloadCount: 18420,
    description: "Token-aligned dark charcoal and slate color theme manifest (zero runtime scripts).",
    source: "curated",
  },
  {
    id: "aide.skill-hygiene-gate",
    name: "skill-hygiene-gate",
    displayName: "Hygiene Gate Skill Pack",
    namespace: "aide",
    version: "2.0.1",
    license: "Apache-2.0",
    downloadCount: 12950,
    description: "Checksum-pinned SKILL.md pack for static quality, license, and secret-redaction checks.",
    source: "curated",
  },
  {
    id: "aide.skill-owasp-auditor",
    name: "skill-owasp-auditor",
    displayName: "OWASP ASI/AST Auditor Skill",
    namespace: "aide",
    version: "1.4.0",
    license: "MIT",
    downloadCount: 9310,
    description: "Pinned security audit prompt and checklist bundle for CaMeL and MCP boundary reviews.",
    source: "curated",
  },
  {
    id: "community.legacy-theme-pack",
    name: "legacy-theme-pack",
    displayName: "Community Custom Theme Pack",
    namespace: "community",
    version: "0.9.3",
    license: "GPL-3.0-only",
    downloadCount: 4120,
    description: "Offline curated reference entry demonstrating license review gating before enablement.",
    source: "curated",
  },
];

const ANTIGRAVITY_MCP_SNIPPET = JSON.stringify(
  {
    mcpServers: {
      "aide-mcp": {
        serverUrl: MCP_ENDPOINT_URL,
        headers: { Authorization: "Bearer ${LOOM_MCP_API_KEY}" },
        timeoutSeconds: 300,
        disabled: false,
      },
    },
  },
  null,
  2,
);

export function classifyLicense(license: string | undefined): "approved" | "review" {
  return APPROVED_LICENSES.has((license ?? "").trim().toLowerCase()) ? "approved" : "review";
}

function isInstalledRecord(item: unknown): item is InstalledExtensionRecord {
  if (!item || typeof item !== "object") return false;
  const r = item as Record<string, unknown>;
  return (
    typeof r.id === "string" && typeof r.name === "string" && typeof r.namespace === "string" &&
    typeof r.version === "string" && typeof r.license === "string" && typeof r.installedAt === "string"
  );
}

function readInstalledExtensions(): InstalledExtensionRecord[] {
  try {
    const raw = window.localStorage.getItem(INSTALLED_EXTENSIONS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter(isInstalledRecord) : [];
  } catch {
    return [];
  }
}

function writeInstalledExtensions(records: InstalledExtensionRecord[]): void {
  try {
    window.localStorage.setItem(INSTALLED_EXTENSIONS_KEY, JSON.stringify(records));
  } catch {
    pushToast("Unable to persist extension metadata in localStorage", "bad");
  }
}

function filterCurated(query: string): ExtensionEntry[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return CURATED_OFFLINE_EXTENSIONS;
  return CURATED_OFFLINE_EXTENSIONS.filter((item) =>
    `${item.displayName} ${item.name} ${item.namespace} ${item.description}`.toLowerCase().includes(needle),
  );
}

function mapOpenVsxResults(payload: unknown): ExtensionEntry[] | null {
  const rows = payload && typeof payload === "object" ? (payload as { extensions?: unknown }).extensions : null;
  if (!Array.isArray(rows)) return null;
  return rows.flatMap((raw): ExtensionEntry[] => {
    if (!raw || typeof raw !== "object") return [];
    const item = raw as Record<string, unknown>;
    const name = typeof item.name === "string" ? item.name.trim() : "";
    const namespace = typeof item.namespace === "string" ? item.namespace.trim() : "";
    if (!name || !namespace) return [];
    const str = (key: string, fallback: string) =>
      typeof item[key] === "string" && String(item[key]).trim() ? String(item[key]).trim() : fallback;
    return [{
      id: `${namespace}.${name}`,
      name,
      displayName: str("displayName", name),
      namespace,
      version: str("version", "0.0.0"),
      license: str("license", "UNKNOWN"),
      downloadCount: typeof item.downloadCount === "number" && Number.isFinite(item.downloadCount) ? item.downloadCount : 0,
      description: str("description", "Sandboxed extension metadata."),
      source: "open-vsx",
    }];
  });
}

function validateStringList(value: unknown, field: string): { ok: true; list: string[] } | { ok: false; error: string } {
  if (value === undefined) return { ok: true, list: [] };
  if (!Array.isArray(value) || value.length > 200 || !value.every((entry) => typeof entry === "string")) {
    return { ok: false, error: `${field} must be an array of at most 200 strings.` };
  }
  return { ok: true, list: value as string[] };
}

/**
 * Validate a signed plugin/skill manifest client-side to mirror loom-api PluginManifest rules
 * and enforce AST10 SHA-256 checksum pinning before calling POST /api/plugins.
 */
export function validateSignedPluginManifest(
  rawJson: string,
): { ok: true; payload: PluginManifestPayload } | { ok: false; error: string } {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawJson);
  } catch {
    return { ok: false, error: "Manifest must be valid JSON." };
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return { ok: false, error: "Manifest must be a JSON object." };
  const obj = parsed as Record<string, unknown>;
  const name = typeof obj.name === "string" ? obj.name.trim() : "";
  const version = typeof obj.version === "string" ? obj.version.trim() : "";
  const license = typeof obj.license === "string" ? obj.license.trim() : "";
  const checksum = typeof obj.checksum_sha256 === "string" ? obj.checksum_sha256.trim().toLowerCase() : "";
  const signature = typeof obj.signature === "string" ? obj.signature.trim() : "";

  if (!name || name.length > 128 || !PLUGIN_NAME_RE.test(name)) {
    return { ok: false, error: "name must be lowercase alphanumeric with '-', '_', or '.' separators." };
  }
  if (!version || version.length > 64) return { ok: false, error: "version is required (max 64 characters)." };
  if (!license || license.length > 128) return { ok: false, error: "license is required (max 128 characters)." };
  if (!SHA256_HEX_RE.test(checksum)) {
    return { ok: false, error: "checksum_sha256 must be a 64-character hexadecimal SHA-256 digest." };
  }
  if (REJECTED_SIGNATURES.has(signature.toLowerCase()) || signature.length > 512) {
    return { ok: false, error: "A valid non-empty Ed25519 signature is required (max 512 characters)." };
  }
  const skills = validateStringList(obj.skills, "skills");
  if (!skills.ok) return skills;
  const roles = validateStringList(obj.roles, "roles");
  if (!roles.ok) return roles;
  return {
    ok: true,
    payload: { name, version, license, skills: skills.list, roles: roles.list, checksum_sha256: checksum, signature },
  };
}

function AntigravityAccessCard() {
  const copyMcpConfig = () => {
    void navigator.clipboard?.writeText(ANTIGRAVITY_MCP_SNIPPET).then(
      () => pushToast("Copied Antigravity MCP config snippet", "good"),
      () => pushToast("Copy the JSON snippet directly below", "info"),
    );
  };
  return (
    <Card
      title="Antigravity & Gemini Access"
      sub="Streamable HTTP MCP bridge and zero-secret credential setup"
      actions={
        <button type="button" className="btn small" onClick={copyMcpConfig}>
          <Copy size={12} aria-hidden="true" />
          <span>Copy MCP JSON</span>
        </button>
      }
    >
      <div className="stack">
        <div className="ext-access-links">
          <a className="ext-access-link" href={MCP_ENDPOINT_URL} target="_blank" rel="noopener noreferrer">
            <Plug size={12} aria-hidden="true" /> MCP: {MCP_ENDPOINT_URL}
          </a>
          <a className="ext-access-link" href="#/governance">
            <KeyRound size={12} aria-hidden="true" /> Gemini API Key Setup (/governance)
          </a>
        </div>
        <pre className="log ext-snippet" aria-label="Antigravity MCP JSON config">{ANTIGRAVITY_MCP_SNIPPET}</pre>
        <span className="muted small">
          Uses {"${LOOM_MCP_API_KEY}"} placeholder only. Never paste live provider or MCP keys into configs.
        </span>
      </div>
    </Card>
  );
}

function ExtensionCard({
  ext, isInstalled, onToggle,
}: { ext: ExtensionEntry; isInstalled: boolean; onToggle: (entry: ExtensionEntry) => void }) {
  const licenseStatus = classifyLicense(ext.license);
  return (
    <article className="ext-card">
      <div className="ext-card-head">
        <div className="grow">
          <div className="ext-card-name">{ext.displayName}</div>
          <div className="ext-card-publisher">{ext.namespace} / v{ext.version}</div>
        </div>
        <Package size={15} aria-hidden="true" />
      </div>
      <p className="ext-card-desc">{ext.description}</p>
      <div className="ext-card-badges">
        <Badge tone={licenseStatus === "approved" ? "good" : "warn"}>{ext.license}: {licenseStatus}</Badge>
        {isInstalled ? <Badge tone="info">Installed</Badge> : null}
      </div>
      <div className="ext-card-gate">{POLICY_GATE_NOTE}</div>
      <div className="ext-card-actions">
        <span className="ext-downloads"><Download size={11} aria-hidden="true" /> {fmtNum(ext.downloadCount)}</span>
        <button
          type="button"
          className={`btn small ${isInstalled ? "danger-outline" : "primary"}`}
          aria-pressed={isInstalled}
          onClick={() => onToggle(ext)}
        >
          {isInstalled ? <><Trash2 size={12} aria-hidden="true" /><span>Uninstall</span></> : <><CheckCircle2 size={12} aria-hidden="true" /><span>Install</span></>}
        </button>
      </div>
    </article>
  );
}

export function ExtensionsDrawer({ selectedExtensionId }: { selectedExtensionId?: string } = {}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ExtensionEntry[]>(CURATED_OFFLINE_EXTENSIONS);
  const [loading, setLoading] = useState(false);
  const [registryMode, setRegistryMode] = useState<"live" | "offline">("offline");
  const [registryNote, setRegistryNote] = useState("Showing curated offline extension and skill packs.");
  const [installed, setInstalled] = useState<InstalledExtensionRecord[]>(() => readInstalledExtensions());
  const [manifestJson, setManifestJson] = useState("");
  const [manifestBusy, setManifestBusy] = useState(false);
  const [manifestFeedback, setManifestFeedback] = useState<{ kind: "error" | "success"; text: string } | null>(null);

  const searchRegistry = useCallback(async (searchQuery: string) => {
    setLoading(true);
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    try {
      const url = `${OPEN_VSX_SEARCH_ENDPOINT}?query=${encodeURIComponent(searchQuery.trim())}&size=12`;
      const res = await fetch(url, {
        method: "GET", credentials: "omit", referrerPolicy: "no-referrer",
        signal: controller.signal, headers: { Accept: "application/json" },
      });
      if (!res.ok) throw new Error(`Registry HTTP ${res.status}`);
      const mapped = mapOpenVsxResults(await res.json());
      if (!mapped) throw new Error("Invalid registry response shape");
      setResults(mapped);
      setRegistryMode("live");
      setRegistryNote(`Live Extensions Registry metadata (${mapped.length} result(s)). No executable code is fetched.`);
    } catch {
      setResults(filterCurated(searchQuery));
      setRegistryMode("offline");
      setRegistryNote("Extensions Registry unreachable or blocked by policy; showing curated offline pack.");
    } finally {
      window.clearTimeout(timer);
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void searchRegistry("");
  }, [searchRegistry]);

  const toggleInstall = (ext: ExtensionEntry) => {
    const exists = installed.some((item) => item.id === ext.id);
    const next = exists
      ? installed.filter((item) => item.id !== ext.id)
      : [...installed, { id: ext.id, name: ext.name, namespace: ext.namespace, version: ext.version, license: ext.license, installedAt: new Date().toISOString() }];
    setInstalled(next);
    writeInstalledExtensions(next);
    pushToast(exists ? `Removed local metadata for ${ext.displayName}` : `Installed metadata for ${ext.displayName}`, exists ? "info" : "good");
  };

  const handleManifestSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const check = validateSignedPluginManifest(manifestJson);
    if (!check.ok) {
      setManifestFeedback({ kind: "error", text: check.error });
      return;
    }
    setManifestBusy(true);
    setManifestFeedback(null);
    try {
      await api.post("/api/plugins", check.payload);
      setManifestFeedback({ kind: "success", text: `Submitted signed manifest ${check.payload.name}@${check.payload.version} to /api/plugins.` });
      setManifestJson("");
      pushToast("Signed plugin manifest submitted", "good");
    } catch (err) {
      setManifestFeedback({ kind: "error", text: err instanceof Error ? err.message : "Request failed" });
    } finally {
      setManifestBusy(false);
    }
  };

  const installedIds = new Set(installed.map((item) => item.id));
  const selectedExt = selectedExtensionId
    ? results.find((item) => item.id === selectedExtensionId) ||
      CURATED_OFFLINE_EXTENSIONS.find((item) => item.id === selectedExtensionId)
    : undefined;

  if (selectedExt) {
    const isInstalled = installedIds.has(selectedExt.id);
    const licenseStatus = classifyLicense(selectedExt.license);
    return (
      <section className="ext-root" aria-label={`Extension details: ${selectedExt.displayName}`}>
        <header className="ext-header">
          <div className="ext-title-group">
            <h2 className="ext-title">{selectedExt.displayName}</h2>
            <span className="muted small">{selectedExt.namespace} / v{selectedExt.version}</span>
          </div>
          <div className="row">
            <a className="btn small ghost ext-detail-back" href="#/extensions">Back to Extensions</a>
            <button type="button" className={`btn small ${isInstalled ? "danger-outline" : "primary"}`} aria-pressed={isInstalled} onClick={() => toggleInstall(selectedExt)}>
              {isInstalled ? "Uninstall" : "Install"}
            </button>
          </div>
        </header>
        <div className="ext-policy-note" role="note">
          <ShieldAlert size={15} aria-hidden="true" />
          <span><strong>Policy Gate:</strong> {POLICY_GATE_NOTE}</span>
        </div>
        <Card title="Overview" sub={`${fmtNum(selectedExt.downloadCount)} downloads`}>
          <p className="ext-card-desc">{selectedExt.description}</p>
          <div className="ext-card-badges">
            <Badge tone={licenseStatus === "approved" ? "good" : "warn"}>{selectedExt.license}: {licenseStatus}</Badge>
            {isInstalled ? <Badge tone="info">Installed</Badge> : null}
          </div>
        </Card>
        <AntigravityAccessCard />
      </section>
    );
  }

  return (
    <section className="ext-root" aria-label="Extensions">
      <header className="ext-header">
        <div className="ext-title-group">
          <h2 className="ext-title">Extensions</h2>
          <span className="muted small">Browse sandboxed themes, skills, and signed manifests</span>
        </div>
        <Badge tone={registryMode === "live" ? "good" : "warn"}>
          {registryMode === "live" ? "Extensions Registry Live" : "Offline Curated Pack"}
        </Badge>
      </header>
      <div className="ext-policy-note" role="note">
        <ShieldAlert size={15} aria-hidden="true" />
        <span><strong>Policy Gate:</strong> {POLICY_GATE_NOTE}</span>
      </div>
      <form className="ext-search-form" onSubmit={(e) => { e.preventDefault(); void searchRegistry(query); }}>
        <div className="ext-search-input-wrap">
          <Search size={14} className="ext-search-icon" aria-hidden="true" />
          <input
            type="search"
            className="ext-search-input"
            aria-label="Search extensions"
            placeholder="Search themes, skill packs, or manifests..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <button type="submit" className="btn small primary" disabled={loading}>
          {loading ? "Searching..." : "Search"}
        </button>
      </form>
      <div className="ext-status-row" role="status">
        <span>{registryNote}</span>
        <Badge tone="muted">{installed.length} installed locally</Badge>
      </div>
      {results.length === 0 ? (
        <div className="empty">
          <div>No matching extension metadata found</div>
          <span className="how">Try a broader keyword or clear the search filter.</span>
        </div>
      ) : (
        <div className="ext-grid">
          {results.map((ext) => (
            <ExtensionCard key={ext.id} ext={ext} isInstalled={installedIds.has(ext.id)} onToggle={toggleInstall} />
          ))}
        </div>
      )}
      <Card
        title="Submit Signed Skill / Plugin Manifest"
        sub="Submits Ed25519-signed, SHA-256-pinned metadata to POST /api/plugins"
      >
        <form className="ext-manifest-form" onSubmit={(e) => void handleManifestSubmit(e)}>
          <label className="field">
            <span>Signed manifest JSON</span>
            <textarea
              className="ext-manifest-textarea"
              aria-label="Signed plugin manifest JSON"
              placeholder='{"name":"demo-skill","version":"1.0.0","license":"MIT","skills":["audit"],"roles":[],"checksum_sha256":"<64-hex>","signature":"ed25519:<sig>"}'
              value={manifestJson}
              onChange={(e) => setManifestJson(e.target.value)}
              spellCheck={false}
            />
          </label>
          {manifestFeedback ? (
            <div className={`ext-feedback ${manifestFeedback.kind}`} role={manifestFeedback.kind === "error" ? "alert" : "status"}>
              {manifestFeedback.kind === "success" ? <ShieldCheck size={14} aria-hidden="true" /> : <ShieldAlert size={14} aria-hidden="true" />}
              <span>{manifestFeedback.text}</span>
            </div>
          ) : null}
          <div className="row end">
            <a className="ext-access-link" href="#/governance">
              <ExternalLink size={11} aria-hidden="true" /> Manage installed plugins
            </a>
            <button type="submit" className="btn small primary" disabled={manifestBusy || !manifestJson.trim()}>
              {manifestBusy ? "Submitting..." : "Submit Signed Manifest"}
            </button>
          </div>
        </form>
      </Card>
      <AntigravityAccessCard />
    </section>
  );
}