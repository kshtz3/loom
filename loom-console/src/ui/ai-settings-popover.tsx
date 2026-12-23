import { KeyRound, ShieldCheck, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { navigate } from "../routes.ts";

export type ReasoningEffort = "low" | "medium" | "high" | "xhigh";
export type ChatMode = "ask" | "plan" | "agent" | "swarm" | "spec";

export interface ProviderCatalogEntry {
  id: string;
  label: string;
  configured: boolean;
  credential_count: number;
  default_model: string;
  models: string[];
  supports_reasoning?: boolean;
}

export interface AdvancedAiSettings {
  provider: string;
  model: string;
  mode: ChatMode;
  reasoningEffort: ReasoningEffort;
  temperature: number;
  maxTokens: number;
  autoFallback: boolean;
  autoDispatch: boolean;
  autoVerify: boolean;
  quarantineReads: boolean;
  showReasoning: boolean;
}

export const DEFAULT_AI_SETTINGS: AdvancedAiSettings = {
  provider: "nvidia",
  model: "nvidia/nemotron-3.5-super-vl-120b-a12b",
  mode: "agent",
  reasoningEffort: "high",
  temperature: 0.35,
  maxTokens: 4096,
  autoFallback: true,
  autoDispatch: true,
  autoVerify: true,
  quarantineReads: true,
  showReasoning: true,
};

export interface AiSettingsPopoverProps {
  settings: AdvancedAiSettings;
  providers: ProviderCatalogEntry[];
  onChange: (patch: Partial<AdvancedAiSettings>) => void;
  onClose: () => void;
}

export function AiSettingsPopover({
  settings,
  providers,
  onChange,
  onClose,
}: AiSettingsPopoverProps) {
  const activeProvider = providers.find((p) => p.id === settings.provider);
  const models = activeProvider?.models ?? (settings.model ? [settings.model] : []);

  return (
    <div className="ai-settings-drawer" role="dialog" aria-label="Advanced AI Settings">
      <div className="ai-settings-head">
        <div className="row gap-xs">
          <SlidersHorizontal size={14} aria-hidden="true" />
          <strong>Advanced AI &amp; Agent Settings</strong>
        </div>
        <button type="button" className="btn ghost small" aria-label="Close AI Settings" onClick={onClose}>
          <X size={13} />
        </button>
      </div>

      <div className="ai-settings-grid">
        <label className="ai-setting-field">
          <span>Provider</span>
          <select
            aria-label="AI Provider setting"
            value={settings.provider}
            onChange={(e) => {
              const nextProv = providers.find((p) => p.id === e.target.value);
              onChange({
                provider: e.target.value,
                model: nextProv?.default_model || settings.model,
              });
            }}
          >
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label} {p.configured ? "(Ready)" : "(Key Needed)"}
              </option>
            ))}
          </select>
        </label>

        <label className="ai-setting-field">
          <span>Model</span>
          <select
            aria-label="AI Model setting"
            value={settings.model}
            onChange={(e) => onChange({ model: e.target.value })}
          >
            {models.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>

        <label className="ai-setting-field">
          <span>Agent Mode</span>
          <select
            aria-label="Execution Mode setting"
            value={settings.mode}
            onChange={(e) => onChange({ mode: e.target.value as ChatMode })}
          >
            <option value="ask">Ask (Read-only Q&amp;A)</option>
            <option value="plan">Plan (Architecture &amp; Tasks)</option>
            <option value="agent">Agent (Single-Scope Build)</option>
            <option value="swarm">Swarm (Multi-Agent Parallel)</option>
            <option value="spec">Spec (Kiro BRD/SRS/SVS)</option>
          </select>
        </label>

        <label className="ai-setting-field">
          <span>Reasoning Effort</span>
          <select
            aria-label="Reasoning Effort setting"
            value={settings.reasoningEffort}
            onChange={(e) => onChange({ reasoningEffort: e.target.value as ReasoningEffort })}
          >
            <option value="low">Low (Fast)</option>
            <option value="medium">Medium (Balanced)</option>
            <option value="high">High (Deep Thinking)</option>
            <option value="xhigh">Extra High (Maximum)</option>
          </select>
        </label>

        <label className="ai-setting-field">
          <span>Temperature ({settings.temperature.toFixed(2)})</span>
          <input
            type="range"
            min="0"
            max="1.5"
            step="0.05"
            aria-label="Temperature setting"
            value={settings.temperature}
            onChange={(e) => onChange({ temperature: Number(e.target.value) })}
          />
        </label>

        <label className="ai-setting-field">
          <span>Max Output Tokens</span>
          <select
            aria-label="Max Tokens setting"
            value={String(settings.maxTokens)}
            onChange={(e) => onChange({ maxTokens: Number(e.target.value) })}
          >
            <option value="1024">1,024</option>
            <option value="2048">2,048</option>
            <option value="4096">4,096</option>
            <option value="8192">8,192</option>
            <option value="16384">16,384</option>
          </select>
        </label>
      </div>

      <div className="ai-settings-toggles">
        <label className="ai-toggle-row">
          <input
            type="checkbox"
            checked={settings.showReasoning}
            onChange={(e) => onChange({ showReasoning: e.target.checked })}
          />
          <span>Show collapsible reasoning &amp; tool traces</span>
        </label>
        <label className="ai-toggle-row">
          <input
            type="checkbox"
            checked={settings.autoFallback}
            onChange={(e) => onChange({ autoFallback: e.target.checked })}
          />
          <span>Allow credential fallback chain when primary is unavailable</span>
        </label>
        <label className="ai-toggle-row">
          <input
            type="checkbox"
            checked={settings.autoDispatch}
            onChange={(e) => onChange({ autoDispatch: e.target.checked })}
          />
          <span>Auto-dispatch /swarm &amp; specialist directives</span>
        </label>
        <label className="ai-toggle-row">
          <input
            type="checkbox"
            checked={settings.autoVerify}
            onChange={(e) => onChange({ autoVerify: e.target.checked })}
          />
          <span>Run 4-Gate Verification after implementation</span>
        </label>
        <label className="ai-toggle-row">
          <input
            type="checkbox"
            checked={settings.quarantineReads}
            onChange={(e) => onChange({ quarantineReads: e.target.checked })}
          />
          <span>
            <ShieldCheck size={12} aria-hidden="true" /> CaMeL Quarantine untrusted repo exploration
          </span>
        </label>
      </div>

      <div className="ai-settings-foot">
        <button
          type="button"
          className="btn ghost small"
          onClick={() => {
            onClose();
            navigate("/governance");
          }}
        >
          <KeyRound size={12} aria-hidden="true" />
          <span>Manage Provider API Keys (Gemini / Kiro / Copilot / Nemotron)</span>
        </button>
        <button type="button" className="btn primary small" onClick={onClose}>
          <Sparkles size={12} aria-hidden="true" />
          <span>Apply</span>
        </button>
      </div>
    </div>
  );
}
