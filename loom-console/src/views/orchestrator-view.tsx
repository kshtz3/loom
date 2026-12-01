import { useState } from "react";
import { Send, Sparkles } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Card, EmptyState } from "../ui/shared.tsx";

interface ChatEntry {
  role: "user" | "assistant" | "error";
  text: string;
}

export function OrchestratorView() {
  const { projectId, projects } = useConsoleStore();
  const [targetProject, setTargetProject] = useState(projectId || projects[0]?.id || "");
  const [objective, setObjective] = useState("");
  const [chatInput, setChatInput] = useState("");
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [busy, setBusy] = useState(false);

  const activePid = targetProject || projectId || projects[0]?.id || "";

  const startMission = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePid || !objective.trim()) return;
    setBusy(true);
    try {
      const res = await api.post<{ id?: string }>("/api/missions", {
        project_id: activePid,
        objective: objective.trim(),
      });
      pushToast(`Mission started${res.id ? ` (${res.id})` : ""}`, "good");
      setObjective("");
      navigate("/missions");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to start mission", "bad");
    } finally {
      setBusy(false);
    }
  };

  const sendChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePid || !chatInput.trim()) return;
    const text = chatInput.trim();
    setChatInput("");
    setMessages((prev) => [...prev, { role: "user", text }]);
    setBusy(true);
    try {
      const res = await api.post<{ reply?: string; message?: string }>("/api/orchestrator/chat", {
        project_id: activePid,
        message: text,
      });
      setMessages((prev) => [...prev, { role: "assistant", text: res.reply || res.message || "Done." }]);
    } catch (err) {
      setMessages((prev) => [...prev, { role: "error", text: err instanceof Error ? err.message : "Error" }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>PM Orchestrator</h1>
          <p className="muted small">Coordinate parallel agents and decompose objectives into missions.</p>
        </div>
      </div>

      <div className="split">
        <Card title="Orchestrator Chat" sub="Plan work and inspect agent decisions">
          <div className="chat">
            <div className="chat-log">
              {messages.length === 0 ? (
                <EmptyState title="Start a conversation" how="Ask the project orchestrator to inspect code, plan a feature, or check blockers." />
              ) : (
                messages.map((m, idx) => (
                  <div key={idx} className={`chat-msg ${m.role}`}>
                    <span className="who">{m.role === "user" ? "You" : m.role === "error" ? "Error" : "Orchestrator"}</span>
                    {m.text}
                  </div>
                ))
              )}
            </div>
            <form className="chat-form" onSubmit={sendChat}>
              <textarea
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder="Message the orchestrator..."
              />
              <button className="btn primary" type="submit" disabled={busy || !activePid}>
                <Send size={14} />
                <span>Send</span>
              </button>
            </form>
          </div>
        </Card>

        <Card title="Launch Mission" sub="Decompose an objective into milestones and parallel agent lanes">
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
                placeholder="Describe the feature, refactor, or bugfix goal..."
                required
              />
            </label>
            <button className="btn primary" type="submit" disabled={busy || !activePid}>
              <Sparkles size={14} />
              <span>Plan &amp; Launch Mission</span>
            </button>
          </form>
        </Card>
      </div>
    </div>
  );
}
