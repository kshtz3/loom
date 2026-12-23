import { useCallback, useState } from "react";
import { Activity, Bot, MessagesSquare, Network, X } from "lucide-react";
import { useConsoleStore } from "../core/store.ts";
import {
  setRightTab,
  setWorkbenchState,
  toggleRightPanel,
  useWorkbenchStore,
  type RightDockTab,
} from "../core/workbench-store.ts";
import { ChatPanel } from "../ui/chat-panel.tsx";
import { TrajectoryPanel } from "../ui/trajectory-panel.tsx";
import { AgentTopologyCanvas } from "./agent-topology-canvas.tsx";
import { ThreadsPanel } from "./threads-panel.tsx";
import { VoiceBar, speakReply } from "./voice-bar.tsx";

const DOCK_TABS: { id: RightDockTab; label: string; icon: React.ReactNode }[] = [
  { id: "chat", label: "Orchestrator", icon: <Bot size={13} /> },
  { id: "topology", label: "Topology", icon: <Network size={13} /> },
  { id: "trajectory", label: "Trajectory", icon: <Activity size={13} /> },
  { id: "threads", label: "Threads", icon: <MessagesSquare size={13} /> },
];

export function RightDock() {
  const { projectId } = useConsoleStore();
  const { rightOpen, rightTab, orchestratorDraft } = useWorkbenchStore();
  const [ttsEnabled, setTtsEnabled] = useState(false);

  const handleDraftConsumed = useCallback(() => {
    setWorkbenchState({ orchestratorDraft: "" });
  }, []);

  const handleTranscript = useCallback((text: string) => {
    setWorkbenchState({ orchestratorDraft: text, rightTab: "chat", rightOpen: true });
  }, []);

  const handleAssistantReply = useCallback(
    (reply: string) => {
      if (ttsEnabled) speakReply(reply);
    },
    [ttsEnabled],
  );

  if (!rightOpen) return null;

  return (
    <aside className="wb-right-dock glass" aria-label="AI Orchestrator Dock">
      <div className="wb-dock-bar">
        <div className="wb-dock-tabs" role="tablist" aria-label="Right AI Dock tabs">
          {DOCK_TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={rightTab === t.id}
              className={`wb-dock-tab ${rightTab === t.id ? "active" : ""}`}
              onClick={() => setRightTab(t.id, true)}
            >
              {t.icon}
              <span>{t.label}</span>
            </button>
          ))}
        </div>
        <button
          type="button"
          className="btn ghost small"
          aria-label="Close right dock"
          onClick={toggleRightPanel}
        >
          <X size={13} />
        </button>
      </div>

      <div className="wb-dock-body">
        {rightTab === "chat" ? (
          <div className="wb-dock-chat">
            <ChatPanel
              projectId={projectId}
              className="wb-embedded-chat"
              externalDraft={orchestratorDraft}
              onDraftConsumed={handleDraftConsumed}
              onAssistantReply={handleAssistantReply}
              footerSlot={
                <VoiceBar
                  onTranscript={handleTranscript}
                  ttsEnabled={ttsEnabled}
                  onToggleTts={() => setTtsEnabled((v) => !v)}
                />
              }
            />
          </div>
        ) : null}

        {rightTab === "topology" ? <AgentTopologyCanvas projectId={projectId} /> : null}

        {rightTab === "trajectory" ? (
          <div className="wb-dock-pad">
            <TrajectoryPanel
              projectId={projectId}
              compact
              onSteerPrompt={(prompt) => handleTranscript(prompt)}
            />
          </div>
        ) : null}

        {rightTab === "threads" ? <ThreadsPanel projectId={projectId} /> : null}
      </div>
    </aside>
  );
}
