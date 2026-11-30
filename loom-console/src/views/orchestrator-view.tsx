import { useState } from "react";
import { Send, Sparkles } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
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
    <div className="split">
      <Card title="PM Orchestrator Chat" sub="Plan work, inspect decisions, and coordinate parallel agents">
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

      <Card title="Launch Mission" sub="Decompose an objective into milestones, tasks, and parallel agent lanes">
        <form className="form" onSubmit={startMission}>
          <label className="field">
            <span>Workspace</span>
            <select value={activePid} onChange={(e) => setTargetProject(e.target.value)}>
              {projects.length === 0 ? <option value="">No projects</option> : null}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </label>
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
  );
}
