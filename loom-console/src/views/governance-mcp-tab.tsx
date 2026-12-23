import { useState } from "react";
import { Check, Copy, Plus, Trash2 } from "lucide-react";
import { relTime, shortId } from "../core/format.ts";
import type { ProjectSummary } from "../core/store.ts";
import { McpClientBridgeCard } from "../ui/mcp-client-bridge-card.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import type { CreatedMcpKeyBanner, McpKeyRow } from "./governance-types.ts";

interface GovernanceMcpTabProps {
  mcpKeys: McpKeyRow[];
  projects: ProjectSummary[];
  defaultProjectScope: string;
  createdMcpKey: CreatedMcpKeyBanner | null;
  copiedMcpToken: boolean;
  onCreateKey: (name: string, projectScope: string, allowedTools: string) => Promise<void>;
  onDeleteKey: (id: string) => Promise<void>;
  onCopyToken: () => Promise<void>;
  onDismissBanner: () => void;
}

export function GovernanceMcpTab({
  mcpKeys,
  projects,
  defaultProjectScope,
  createdMcpKey,
  copiedMcpToken,
  onCreateKey,
  onDeleteKey,
  onCopyToken,
  onDismissBanner,
}: GovernanceMcpTabProps) {
  const [mcpKeyName, setMcpKeyName] = useState("");
  const [mcpProjectScope, setMcpProjectScope] = useState(defaultProjectScope);
  const [mcpAllowedTools, setMcpAllowedTools] = useState("tasks, board, files");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = mcpKeyName.trim();
    if (!trimmed) return;
    await onCreateKey(trimmed, mcpProjectScope, mcpAllowedTools);
    setMcpKeyName("");
  };

  return (
    <div className="stack">
      {createdMcpKey ? (
        <Card
          title="New External MCP Key Token"
          sub="Copy this token now. It is shown only once and hashed at rest."
          actions={
            <div className="row">
              <button type="button" className="btn primary small" onClick={() => void onCopyToken()}>
                {copiedMcpToken ? <Check size={13} /> : <Copy size={13} />}
                <span>{copiedMcpToken ? "Copied" : "Copy Token"}</span>
              </button>
              <button type="button" className="btn ghost small" onClick={onDismissBanner}>
                Dismiss
              </button>
            </div>
          }
        >
          <div className="stack">
            <div className="row">
              <strong>{createdMcpKey.name}</strong>
              <Badge tone="good">Created once</Badge>
              <Badge tone="info">
                {createdMcpKey.project_ids.length > 0 ? createdMcpKey.project_ids.join(", ") : "All projects"}
              </Badge>
            </div>
            <pre className="log" aria-label="Created MCP API token">{createdMcpKey.token}</pre>
            {createdMcpKey.allowed_tools.length > 0 ? (
              <div className="chips">
                {createdMcpKey.allowed_tools.map((tool) => (
                  <Badge key={tool} tone="violet">{tool}</Badge>
                ))}
              </div>
            ) : null}
          </div>
        </Card>
      ) : null}

      <div className="split">
        <Card
          title="External MCP API Keys"
          sub="Layer 1 Bearer keys scoped to projects and allowed Streamable HTTP tools"
        >
          {mcpKeys.length === 0 ? (
            <EmptyState
              title="No external MCP keys issued"
              how="Create a project- and tool-scoped key on the right for external MCP clients."
            />
          ) : (
            <div className="list">
              {mcpKeys.map((k) => {
                const revoked = Boolean(k.revoked_at);
                const scopes = Array.isArray(k.project_ids) && k.project_ids.length > 0
                  ? k.project_ids.join(", ")
                  : "All projects";
                const tools = Array.isArray(k.allowed_tools) ? k.allowed_tools : [];
                return (
                  <div key={k.id} className="item">
                    <div className="grow">
                      <div className="row">
                        <strong>{k.name || shortId(k.id)}</strong>
                        <span className="entity-id">{k.masked || k.prefix || shortId(k.id)}</span>
                        <Badge tone={revoked ? "bad" : "good"}>{revoked ? "Revoked" : "Active"}</Badge>
                      </div>
                      <div className="meta">
                        Projects: {scopes}
                        {k.rate_limit ? ` | Rate limit: ${k.rate_limit}/min` : ""}
                        {k.created_at ? ` | Created: ${relTime(k.created_at)}` : ""}
                      </div>
                      {tools.length > 0 ? (
                        <div className="chips mt-xs">
                          {tools.map((tool) => (
                            <Badge key={tool} tone="info">{tool}</Badge>
                          ))}
                        </div>
                      ) : (
                        <div className="meta">Allowed tools: None</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className="btn ghost small"
                      aria-label={`Delete MCP key ${k.name || k.id}`}
                      onClick={() => void onDeleteKey(k.id)}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <Card
          title="Issue External MCP Key"
          sub="Bind a Layer 1 Bearer key to a project scope and allowed tool groups"
        >
          <form className="form" onSubmit={(e) => void handleSubmit(e)}>
            <label className="field">
              <span>Key Name</span>
              <input
                value={mcpKeyName}
                onChange={(e) => setMcpKeyName(e.target.value)}
                placeholder="e.g. external-ci-mcp"
                required
              />
            </label>
            <div className="field">
              <span>Project Scope</span>
              <SearchableSelect
                ariaLabel="MCP key project scope"
                value={mcpProjectScope}
                onChange={(val) => setMcpProjectScope(val)}
                options={[
                  { value: "*", label: "All projects", subtitle: "Combined workspace access" },
                  ...projects.map((p) => ({
                    value: p.id,
                    label: p.name,
                    subtitle: p.root_path,
                  })),
                ]}
              />
            </div>
            <label className="field">
              <span>Allowed Tools</span>
              <input
                value={mcpAllowedTools}
                onChange={(e) => setMcpAllowedTools(e.target.value)}
                placeholder="tasks, board, files, git"
              />
              <small>Comma-separated MCP tool groups or tool names</small>
            </label>
            <button className="btn primary" type="submit">
              <Plus size={14} />
              <span>Issue MCP Key</span>
            </button>
          </form>
        </Card>
      </div>

      <McpClientBridgeCard activeToken={createdMcpKey?.token} />
    </div>
  );
}
