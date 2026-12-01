import { useCallback, useEffect, useState } from "react";
import { api } from "../core/api-client.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";

export interface PluginRow {
  id: string;
  name: string;
  version: string;
  license: string;
  checksum_sha256: string;
  signer_fingerprint: string;
  signature_verified: boolean;
  enabled: boolean;
  pinned: boolean;
  skills: string[];
  roles: string[];
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "Request failed";
}

export function PluginMarketplace() {
  const [plugins, setPlugins] = useState<PluginRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [manifest, setManifest] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await api.get<PluginRow[]>("/api/plugins");
      setPlugins(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (run: () => Promise<unknown>, done: string) => {
    try {
      await run();
      pushToast(done, "good");
      await load();
    } catch (err) {
      pushToast(errorText(err), "bad");
    }
  };

  const install = (e: React.FormEvent) => {
    e.preventDefault();
    let body: unknown;
    try {
      body = JSON.parse(manifest);
    } catch {
      pushToast("Manifest is not valid JSON", "bad");
      return;
    }
    void act(async () => {
      await api.post("/api/plugins", body);
      setManifest("");
    }, "Plugin installed");
  };

  if (loading) return <LoadingState label="Loading plugins..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <Card title="Plugin Marketplace" sub="Signed bundles with an approved license">
      {plugins.length === 0 ? (
        <EmptyState title="No plugins installed" how="Paste a signed manifest below to install one." />
      ) : (
        <ul className="list">
          {plugins.map((p) => (
            <li key={p.id} className="item">
              <div className="grow">
                <div className="title">{p.name} {p.version}</div>
                <div className="meta">{p.skills.length} skills, {p.roles.length} roles</div>
              </div>
              <Badge tone="info">{p.license}</Badge>
              <Badge tone={p.signature_verified ? "good" : "bad"}>
                {p.signature_verified ? "signature verified" : "unverified"}
              </Badge>
              {p.pinned ? <Badge tone="violet">pinned</Badge> : null}
              <Badge tone={p.enabled ? "good" : "muted"}>{p.enabled ? "enabled" : "disabled"}</Badge>
              <button
                className="btn small"
                type="button"
                onClick={() => act(() => api.put(`/api/plugins/${p.id}/enabled`, { value: !p.enabled }), p.enabled ? "Plugin disabled" : "Plugin enabled")}
              >
                {p.enabled ? "Disable" : "Enable"}
              </button>
              <button
                className="btn small ghost"
                type="button"
                onClick={() => act(() => api.put(`/api/plugins/${p.id}/pinned`, { value: !p.pinned }), p.pinned ? "Version unpinned" : "Version pinned")}
              >
                {p.pinned ? "Unpin" : "Pin version"}
              </button>
              <button
                className="btn small danger-outline"
                type="button"
                disabled={p.enabled}
                onClick={() => act(() => api.del(`/api/plugins/${p.id}`), "Plugin removed")}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form className="form" onSubmit={install}>
        <label className="field">
          <span>Signed manifest (JSON)</span>
          <textarea value={manifest} onChange={(e) => setManifest(e.target.value)} aria-label="Signed manifest" />
        </label>
        <div className="row end">
          <button className="btn primary" type="submit" disabled={!manifest.trim()}>Install plugin</button>
        </div>
      </form>
    </Card>
  );
}
