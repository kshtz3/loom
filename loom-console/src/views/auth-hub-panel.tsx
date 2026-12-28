import { useCallback, useEffect, useState } from "react";
import { Copy, RefreshCw, ShieldCheck, Terminal } from "lucide-react";

import { api } from "../core/api-client.ts";
import { detectLocalClis } from "../core/desktop-bridge.ts";
import { probeLocalOllama, type LocalOllamaStatus } from "../core/desktop-git.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";

const MCP_SNIPPET = JSON.stringify(
  {
    mcpServers: {
      "loom-mcp": {
        type: "http",
        url: "http://127.0.0.1:7061/mcp/",
        headers: { Authorization: "Bearer ${LOOM_MCP_API_KEY}" },
      },
    },
  },
  null,
  2,
);

export interface AuthHubProvider {
  id: string;
  label: string;
  configured: boolean;
  credential_count: number;
  auth_method: string;
  cli_binary?: string | null;
  cli_detected?: boolean;
  connect_hint: string;
  external_token_scraping: boolean;
}

interface AuthHubPayload {
  policy?: string;
  providers?: AuthHubProvider[];
}

const METHOD_LABELS: Record<string, string> = {
  api_key: "API Key",
  oauth_device_flow: "GitHub Device Flow",
  api_key_or_mcp: "API Key / MCP",
  cli_or_api_key: "CLI / API Key",
  local_endpoint: "Local Endpoint",
};

export function AuthHubPanel({ projectId }: { projectId: string }) {
  const [providers, setProviders] = useState<AuthHubProvider[]>([]);
  const [policy, setPolicy] = useState("sanctioned_auth_only");
  const [ollama, setOllama] = useState<LocalOllamaStatus | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const [res, hostClis, ollamaStatus] = await Promise.all([
        api.get<AuthHubPayload>(`/api/orchestrator/auth-hub${qs}`),
        detectLocalClis(),
        probeLocalOllama(),
      ]);
      setOllama(ollamaStatus);
      const items = Array.isArray(res?.providers) ? res.providers : [];
      setProviders(
        items.map((p) => {
          const binary = p.cli_binary || "";
          const local = binary ? hostClis[binary] : undefined;
          return local && local.detected ? { ...p, cli_detected: true } : p;
        }),
      );
      if (res?.policy) setPolicy(res.policy);
    } catch {
      setProviders([]);
    } finally {
      setBusy(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Card
      title="Provider Auth Hub"
      sub="Sanctioned sign-in methods for Copilot, Gemini, Kiro, Nemotron, OpenRouter, and local Ollama"
      actions={
        <div className="row">
          <Badge tone="good">
            <ShieldCheck size={12} /> {policy === "sanctioned_auth_only" ? "Zero Token Scraping" : policy}
          </Badge>
          {ollama ? (
            <Badge tone={ollama.reachable ? "good" : "muted"}>
              Ollama: {ollama.reachable ? "online" : "offline"}
            </Badge>
          ) : null}
          <button className="btn ghost small" type="button" onClick={() => void load()} disabled={busy}>
            <RefreshCw size={12} /> {busy ? "Refreshing..." : "Refresh"}
          </button>
        </div>
      }
    >
      {providers.length === 0 ? (
        <EmptyState title="No provider auth metadata available" how="Ensure loom-api is healthy and refresh." />
      ) : (
        <div className="list">
          {providers.map((p) => (
            <div key={p.id} className="item">
              <div className="grow">
                <div className="row wrap">
                  <strong>{p.label}</strong>
                  <Badge tone={p.configured ? "good" : "muted"}>
                    {p.configured ? `Connected (${p.credential_count})` : "Not connected"}
                  </Badge>
                  <Badge tone="info">{METHOD_LABELS[p.auth_method] || p.auth_method}</Badge>
                  {p.cli_binary ? (
                    <Badge tone={p.cli_detected ? "violet" : "muted"}>
                      <Terminal size={11} /> {p.cli_binary}: {p.cli_detected ? "detected" : "missing"}
                    </Badge>
                  ) : null}
                </div>
                <div className="meta">{p.connect_hint}</div>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="stack">
        <div className="row">
          <strong>External MCP Client Config (Antigravity / Gemini / Kiro)</strong>
          <span className="spacer" />
          <button
            className="btn ghost small"
            type="button"
            onClick={() => {
              void navigator.clipboard?.writeText(MCP_SNIPPET);
              pushToast("Copied loom-mcp config snippet", "good");
            }}
          >
            <Copy size={12} /> Copy Config
          </button>
        </div>
        <pre className="ide-terminal">{MCP_SNIPPET}</pre>
      </div>
    </Card>
  );
}
