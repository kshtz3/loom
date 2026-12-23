import { useCallback, useEffect, useState } from "react";
import { Bot, Compass, Network, Play, Send, Sparkles, User } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { LoopStepper } from "../ui/loop-stepper.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import { CollapsibleStepCard, TrajectoryPanel, type ReasoningStep } from "../ui/trajectory-panel.tsx";
import { AgentTopologyCanvas } from "../workbench/agent-topology-canvas.tsx";
import { VoiceBar, speakReply } from "../workbench/voice-bar.tsx";

interface ChatEntry {
  id?: string | number;
  role: "user" | "assistant" | "error";
  text: string;
  model?: string;
  latencyMs?: number | null;
  createdAt?: string;
  steps?: ReasoningStep[];
}

interface RawChatRow {
  id?: string | number;
  role?: string;
  content?: string;
  created_at?: string;
}

const STEERING_CHIPS = [
  "Inspect current blockers and propose next steps",
  "Summarize recent tool calls and test verification status",
  "Audit risk gates and pending approvals for this workspace",
  "Re-plan remaining tasks to minimize parallel conflicts",
];

const SLASH_COMMAND_CHIPS = ["/brd", "/srs", "/svs", "/swarm", "/verify"] as const;
const ROLE_MENTION_CHIPS = ["@architect", "@backend", "@frontend", "@challenger", "@auditor"] as const;

export function OrchestratorView({
  fixedProjectId,
  embedded = false,
}: {
  fixedProjectId?: string;
  embedded?: boolean;
}) {
  const { projectId, projects } = useConsoleStore();
  const [targetProject, setTargetProject] = useState(fixedProjectId || projectId || projects[0]?.id || "");
  const [objective, setObjective] = useState("");
  const [chatInput, setChatInput] = useState("");
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [cockpitTab, setCockpitTab] = useState<"trajectory" | "topology">("trajectory");
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [dispatching, setDispatching] = useState(false);
  const [busy, setBusy] = useState(false);

  const activePid = fixedProjectId || targetProject || projectId || projects[0]?.id || "";

  const loadChatHistory = useCallback(async () => {
    if (!activePid) {
      setMessages([]);
      return;
    }
    try {
      const rows = await api.get<RawChatRow[]>(`/api/orchestrator/chat?project_id=${encodeURIComponent(activePid)}`);
      if (Array.isArray(rows)) {
        setMessages(
          rows.map((r, idx) => ({
            id: r.id ?? idx,
            role: r.role === "user" ? "user" : r.role === "error" ? "error" : "assistant",
            text: r.content || "",
            createdAt: r.created_at,
          })),
        );
      }
    } catch {
      // keep current messages on transient error
    }
  }, [activePid]);

  useEffect(() => {
    if (fixedProjectId) {
      setTargetProject(fixedProjectId);
    }
  }, [fixedProjectId]);

  useEffect(() => {
    void loadChatHistory();
  }, [loadChatHistory]);

  const dispatchNow = async () => {
    setDispatching(true);
    try {
      const res = await api.post<{ dispatch?: string }>("/api/orchestrator/dispatch", {
        project_id: activePid || undefined,
      });
      pushToast(res?.dispatch || "AIDE dispatch cycle completed", "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Dispatch failed", "bad");
    } finally {
      setDispatching(false);
    }
  };

  const startMission = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePid || !objective.trim()) return;
    setBusy(true);
    try {
      const res = await api.post<{ id?: string }>("/api/missions", {
        project_id: activePid,
        goal: objective.trim(),
        autostart: true,
      });
      pushToast(`Mission started${res.id ? ` (${res.id})` : ""}`, "good");
      setObjective("");
      if (!embedded) {
        navigate(`/projects/${encodeURIComponent(activePid)}`);
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to start mission", "bad");
    } finally {
      setBusy(false);
    }
  };

  const sendChatText = async (rawText: string) => {
    if (!activePid || !rawText.trim()) return;
    const text = rawText.trim();
    setChatInput("");
    setMessages((prev) => [...prev, { role: "user", text, createdAt: new Date().toISOString() }]);
    setBusy(true);
    try {
      const res = await api.post<{ reply?: string; message?: string; model?: string; latency_ms?: number }>(
        "/api/orchestrator/chat",
        {
          project_id: activePid,
          message: text,
        },
      );
      const replyText = res.reply || res.message || "Done.";
      const traceStep: ReasoningStep = {
        id: `turn-${Date.now()}`,
        kind: "reasoning",
        title: "Supervisor Grounded Synthesis",
        actor: res.model || "orchestrator",
        status: "ok",
        timestamp: new Date().toISOString(),
        latencyMs: res.latency_ms ?? null,
        summary: `Evaluated live project state for ${activePid} before responding.`,
        details: `Prompt: ${text}`,
      };
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: replyText,
          model: res.model,
          latencyMs: res.latency_ms ?? null,
          createdAt: new Date().toISOString(),
          steps: [traceStep],
        },
      ]);
      if (ttsEnabled) speakReply(replyText);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "error", text: err instanceof Error ? err.message : "Error", createdAt: new Date().toISOString() },
      ]);
    } finally {
      setBusy(false);
    }
  };

  const handleChatSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void sendChatText(chatInput);
  };

  const insertQuickToken = (token: string) => {
    setChatInput((prev) => {
      if (!prev.trim()) return `${token} `;
      const sep = prev.endsWith(" ") || prev.endsWith("\n") ? "" : " ";
      return `${prev}${sep}${token} `;
    });
  };

  return (
    <div className="stack section-gap">
      {!embedded ? (
        <div className="view-head">
          <div>
            <h1>AIDE Supervisor Orchestrator</h1>
            <p className="muted small">
              AIDE supervisor steering, reasoning trace, live agent topology, and mission decomposition.
            </p>
          </div>
          <div className="row gap-sm">
            <button
              type="button"
              className="btn primary small"
              disabled={dispatching}
              onClick={() => void dispatchNow()}
            >
              <Play size={13} />
              <span>{dispatching ? "Dispatching..." : "Dispatch Now"}</span>
            </button>
          </div>
        </div>
      ) : null}

      <div className="split">
        <Card
          title="Supervisor Chat"
          sub="Natural-language steering with collapsible reasoning, voice dictation, and tool-call traces"
          actions={
            <div className="row gap-sm">
              {embedded ? (
                <button
                  type="button"
                  className="btn small"
                  disabled={dispatching}
                  onClick={() => void dispatchNow()}
                >
                  <Play size={12} /> Dispatch Now
                </button>
              ) : null}
              {activePid ? <Badge tone="violet">{activePid}</Badge> : <Badge tone="muted">No project</Badge>}
            </div>
          }
        >
          <div className="supervisor-chat">
            <div className="chat-log">
              {messages.length === 0 ? (
                <EmptyState
                  title="Ready for Supervisor Steering"
                  how="Ask AIDE Orchestrator to inspect blockers, explain a diff, or steer the active agent swarm."
                />
              ) : (
                messages.map((m, idx) => (
                  <div key={m.id ?? idx} className={`chat-turn ${m.role}`}>
                    <div className="chat-turn-head">
                      <span className="chat-avatar" aria-hidden="true">
                        {m.role === "user" ? <User size={13} /> : <Bot size={13} />}
                      </span>
                      <strong>{m.role === "user" ? "Supervisor" : m.role === "error" ? "Error" : "AIDE Orchestrator"}</strong>
                      {m.model ? <Badge tone="muted">{m.model}</Badge> : null}
                      {m.latencyMs ? <span className="muted small">{m.latencyMs}ms</span> : null}
                      <span className="spacer" />
                      {m.createdAt ? <span className="muted small">{relTime(m.createdAt)}</span> : null}
                    </div>
                    {m.steps && m.steps.length > 0 ? (
                      <div className="chat-turn-steps">
                        {m.steps.map((step) => (
                          <CollapsibleStepCard key={step.id} step={step} />
                        ))}
                      </div>
                    ) : null}
                    <div className="chat-turn-body">{m.text}</div>
                  </div>
                ))
              )}
              {busy ? (
                <div className="chat-pending">
                  <span className="spinner" aria-hidden="true" />
                  <span>Synthesizing live workspace state...</span>
                </div>
              ) : null}
            </div>

            <div className="steering-bar">
              <div className="steering-chips" aria-label="Quick steering prompts">
                {STEERING_CHIPS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    className="chip-btn"
                    disabled={busy || !activePid}
                    onClick={() => setChatInput(chip)}
                  >
                    <Compass size={12} aria-hidden="true" />
                    <span>{chip}</span>
                  </button>
                ))}
              </div>
              <div className="steering-tokens" aria-label="Slash commands and role mentions">
                {SLASH_COMMAND_CHIPS.map((cmd) => (
                  <button
                    key={cmd}
                    type="button"
                    className="chip-btn slash-chip"
                    disabled={busy || !activePid}
                    onClick={() => insertQuickToken(cmd)}
                  >
                    {cmd}
                  </button>
                ))}
                {ROLE_MENTION_CHIPS.map((role) => (
                  <button
                    key={role}
                    type="button"
                    className="chip-btn role-chip"
                    disabled={busy || !activePid}
                    onClick={() => insertQuickToken(role)}
                  >
                    {role}
                  </button>
                ))}
              </div>
              <VoiceBar
                onTranscript={(text) => setChatInput((prev) => (prev ? `${prev} ${text}` : text))}
                ttsEnabled={ttsEnabled}
                onToggleTts={() => setTtsEnabled((v) => !v)}
              />
              <form className="chat-form" onSubmit={handleChatSubmit}>
                <textarea
                  value={chatInput}
                  aria-label="Natural-language supervisor steering"
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void sendChatText(chatInput);
                    }
                  }}
                  placeholder="Steer the swarm in natural language (Enter to send, Shift+Enter for newline)..."
                />
                <button className="btn primary" type="submit" disabled={busy || !activePid || !chatInput.trim()}>
                  <Send size={14} />
                  <span>Steer</span>
                </button>
              </form>
            </div>
          </div>
        </Card>

        <div className="stack">
          <Card title="Autonomous Loop" sub="Ten-phase loop with persisted checkpoints">
            <LoopStepper projectId={activePid} />
          </Card>
          <Card title="Launch Mission" sub="Decompose an objective into milestones and parallel SDLC lanes">
            <form className="form" onSubmit={startMission}>
              <div className="field">
                <span>Workspace</span>
                <SearchableSelect
                  ariaLabel="Mission workspace"
                  value={activePid}
                  onChange={(val) => setTargetProject(val)}
                  placeholder="No projects"
                  options={projects.map((p) => ({
                    value: p.id,
                    label: p.name,
                    subtitle: p.root_path,
                  }))}
                />
              </div>
              <label className="field">
                <span>Objective</span>
                <textarea
                  value={objective}
                  onChange={(e) => setObjective(e.target.value)}
                  placeholder="Describe the feature, refactor, or verification goal..."
                  required
                />
              </label>
              <button className="btn primary" type="submit" disabled={busy || !activePid}>
                <Sparkles size={14} />
                <span>Plan &amp; Launch Mission</span>
              </button>
            </form>
          </Card>

          <Card
            title="Trajectory &amp; Swarm Cockpit"
            sub="Checklist, collapsible steps, live agent topology, and timeline scrubber"
            actions={
              <div className="tabs" role="tablist" aria-label="Cockpit view">
                <button
                  type="button"
                  role="tab"
                  aria-selected={cockpitTab === "trajectory"}
                  className={cockpitTab === "trajectory" ? "active" : ""}
                  onClick={() => setCockpitTab("trajectory")}
                >
                  Trajectory
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={cockpitTab === "topology"}
                  className={cockpitTab === "topology" ? "active" : ""}
                  onClick={() => setCockpitTab("topology")}
                >
                  <Network size={12} /> Agent Topology
                </button>
              </div>
            }
          >
            {cockpitTab === "topology" ? (
              <AgentTopologyCanvas projectId={activePid} />
            ) : (
              <TrajectoryPanel
                projectId={activePid}
                compact
                onSteerPrompt={(prompt) => setChatInput(prompt)}
              />
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
