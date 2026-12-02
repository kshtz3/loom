import { useState } from "react";
import { Copy, Plug } from "lucide-react";
import { pushToast } from "../core/store.ts";
import { Badge, Card } from "./shared.tsx";

type ClientId = "antigravity" | "kiro" | "vscode" | "cursor" | "claude";

interface ClientGuide {
  id: ClientId;
  label: string;
  configPath: string;
  note: string;
  buildSnippet: (mcpUrl: string, token: string) => string;
}

const CLIENT_GUIDES: ClientGuide[] = [
  {
    id: "antigravity",
    label: "Antigravity",
    configPath: "~/.gemini/config/mcp_config.json",
    note: "Streamable HTTP MCP connection for Google Antigravity IDE & agents.",
    buildSnippet: (mcpUrl, token) =>
      JSON.stringify(
        {
          mcpServers: {
            "loom-mcp": {
              serverUrl: mcpUrl,
              headers: { Authorization: `Bearer ${token}` },
              timeoutSeconds: 300,
              disabled: false,
            },
          },
        },
        null,
        2,
      ),
  },
  {
    id: "kiro",
    label: "Kiro",
    configPath: ".kiro/settings/mcp.json",
    note: "Workspace-scoped Streamable HTTP MCP config for Kiro agents.",
    buildSnippet: (mcpUrl, token) =>
      JSON.stringify(
        {
          mcpServers: {
            "loom-mcp": {
              url: mcpUrl,
              transport: "streamable-http",
              headers: { Authorization: `Bearer ${token}` },
              disabled: false,
            },
          },
        },
        null,
        2,
      ),
  },
  {
    id: "vscode",
    label: "VS Code / Cline",
    configPath: "cline_mcp_settings.json / .vscode/mcp.json",
    note: "Connects VS Code Copilot or Cline extension agents to Loom over Streamable HTTP.",
    buildSnippet: (mcpUrl, token) =>
      JSON.stringify(
        {
          mcpServers: {
            "loom-mcp": {
              url: mcpUrl,
              type: "streamableHttp",
              headers: { Authorization: `Bearer ${token}` },
              disabled: false,
            },
          },
        },
        null,
        2,
      ),
  },
  {
    id: "cursor",
    label: "Cursor",
    configPath: ".cursor/mcp.json",
    note: "Project-scoped Cursor MCP server registration.",
    buildSnippet: (mcpUrl, token) =>
      JSON.stringify(
        {
          mcpServers: {
            "loom-mcp": {
              url: mcpUrl,
              headers: { Authorization: `Bearer ${token}` },
            },
          },
        },
        null,
        2,
      ),
  },
  {
    id: "claude",
    label: "Claude Code",
    configPath: "Terminal CLI command",
    note: "Register Loom Streamable HTTP MCP in Claude Code CLI.",
    buildSnippet: (mcpUrl, token) =>
      `claude mcp add --transport http loom-mcp ${mcpUrl} --header "Authorization: Bearer ${token}"`,
  },
];

export function McpClientBridgeCard({ activeToken }: { activeToken?: string | null }) {
  const [clientId, setClientId] = useState<ClientId>("antigravity");
  const mcpUrl =
    typeof window !== "undefined"
      ? `${window.location.protocol}//${window.location.hostname}:7063/mcp/`
      : "http://localhost:7063/mcp/";
  const tokenValue = activeToken || "${LOOM_MCP_API_KEY}";
  const guide = CLIENT_GUIDES.find((g) => g.id === clientId) || CLIENT_GUIDES[0];
  const snippet = guide.buildSnippet(mcpUrl, tokenValue);

  const copySnippet = () => {
    void navigator.clipboard?.writeText(snippet).then(
      () => pushToast(`Copied ${guide.label} MCP config`, "good"),
      () => pushToast("Copy from snippet box below", "info"),
    );
  };

  return (
    <Card
      title="Connect External IDEs &amp; AI Agents (MCP Bridge)"
      sub="Incorporate VS Code, Kiro, Antigravity, Cline, Cursor, or Claude Code agents with Loom over Streamable HTTP"
      actions={
        <button type="button" className="btn small" onClick={copySnippet}>
          <Copy size={13} /> Copy {guide.label} Config
        </button>
      }
    >
      <div className="stack">
        <div className="tabs" role="tablist" aria-label="External IDE MCP clients">
          {CLIENT_GUIDES.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={clientId === item.id}
              className={clientId === item.id ? "active" : ""}
              onClick={() => setClientId(item.id)}
            >
              <Plug size={12} /> {item.label}
            </button>
          ))}
        </div>
        <div className="row">
          <Badge tone="info">{guide.configPath}</Badge>
          <span className="muted small">{guide.note}</span>
        </div>
        <pre className="log" aria-label="External MCP client config">
          {snippet}
        </pre>
      </div>
    </Card>
  );
}
