import { useCallback, useEffect, useState } from "react";
import { Activity, Bot, MessagesSquare, Network, SlidersHorizontal, X } from "lucide-react";
import { api } from "../core/api-client.ts";
import { isAuthenticated, useConsoleStore } from "../core/store.ts";
import {
  setAiModelSelection,
  setAiSettingsOpen,
  setRightTab,
  setWorkbenchState,
  toggleRightPanel,
  useWorkbenchStore,
  type RightDockTab,
} from "../core/workbench-store.ts";
import { ChatPanel } from "../ui/chat-panel.tsx";
import { EmptyState } from "../ui/shared.tsx";
import { TrajectoryPanel } from "../ui/trajectory-panel.tsx";
import { AgentTopologyCanvas } from "./agent-topology-canvas.tsx";
import { AiActivityStrip } from "./ai-activity-strip.tsx";
import { ThreadsPanel } from "./threads-panel.tsx";
import { VoiceBar, speakReply } from "./voice-bar.tsx";

interface ProviderEntry {
  id: string;
  label: string;
  configured?: boolean;
  default_model?: string;
  models?: string[];
}

const DOCK_TABS: { id: RightDockTab; label: string; icon: React.ReactNode }[] = [
  { id: "chat", label: "Orchestrator", icon: <Bot size={12} /> },
  { id: "topology", label: "Topology", icon: <Network size={12} /> },
  { id: "trajectory", label: "Trajectory", icon: <Activity size={12} /> },
  { id: "threads", label: "Threads", icon: <MessagesSquare size={12} /> },
];

export function RightDock() {
  const store = useConsoleStore();
  const { projectId, token, desktopSessionActive } = store;
  const authed = isAuthenticated(store) && !store.needsLogin;
  const {
    rightOpen,
    rightTab,
    orchestratorDraft,
    aiSettingsOpen,
    selectedAiProvider,
    selectedAiModel,
  } = useWorkbenchStore();
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [providers, setProviders] = useState<ProviderEntry[]>([]);

  useEffect(() => {
    if (!aiSettingsOpen || (!token && !desktopSessionActive)) return;
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    void api
      .get<{ providers?: ProviderEntry[] }>(`/api/orchestrator/providers${qs}`)
      .then((res) => {
        if (Array.isArray(res?.providers)) {
          setProviders(res.providers);
          if (!selectedAiProvider && res.providers.length > 0) {
            const first = res.providers.find((p) => p.configured) || res.providers[0];
            setAiModelSelection(first.id, first.default_model || first.models?.[0] || "");
          }
        }
      })
      .catch(() => setProviders([]));
  }, [aiSettingsOpen, projectId, token, desktopSessionActive, selectedAiProvider]);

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

  const activeProvider = providers.find((p) => p.id === selectedAiProvider) || providers[0];
  const models = activeProvider?.models || (selectedAiModel ? [selectedAiModel] : []);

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
        <div className="wb-dock-actions">
          <button
            type="button"
            className={`wb-tiny-btn ${aiSettingsOpen ? "active" : ""}`}
            aria-label="Toggle AI model switcher"
            title="AI Provider & Model"
            onClick={() => setAiSettingsOpen(!aiSettingsOpen)}
          >
            <SlidersHorizontal size={12} />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Close right dock"
            title="Close AI Chat (Ctrl+Alt+B)"
            onClick={toggleRightPanel}
          >
            <X size={13} />
          </button>
        </div>
      </div>

      {aiSettingsOpen ? (
        <div className="wb-ai-quickbar" role="region" aria-label="Quick AI Model Switcher">
          {providers.length > 0 ? (
            <>
              <select
                aria-label="Quick AI provider"
                value={activeProvider?.id || ""}
                onChange={(e) => {
                  const nextProv = providers.find((p) => p.id === e.target.value);
                  setAiModelSelection(
                    e.target.value,
                    nextProv?.default_model || nextProv?.models?.[0] || "",
                  );
                }}
              >
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
              <select
                aria-label="Quick AI model"
                value={selectedAiModel || activeProvider?.default_model || ""}
                onChange={(e) => setAiModelSelection(activeProvider?.id || "", e.target.value)}
              >
                {models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </>
          ) : (
            <span className="muted small">Configure providers in Governance &amp; Cells.</span>
          )}
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Close AI model switcher"
            onClick={() => setAiSettingsOpen(false)}
          >
            <X size={11} />
          </button>
        </div>
      ) : null}

      <div className="wb-dock-body">
        {rightTab === "chat" ? (
          authed ? (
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
          ) : (
            <div className="wb-dock-pad">
              <EmptyState title="AIDE Orchestrator" how="Sign in to connect live agent chat and steering." />
            </div>
          )
        ) : null}

        {rightTab === "topology" ? <AgentTopologyCanvas projectId={projectId} /> : null}

        {rightTab === "trajectory" ? (
          <div className="wb-dock-pad">
            <AiActivityStrip projectId={projectId} compact />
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
