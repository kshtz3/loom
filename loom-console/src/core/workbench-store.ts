import { useSyncExternalStore } from "react";

export type ActivitySection = "control" | "explorer" | "agents" | "git" | "quality" | "tools";
export type BottomDrawerTab = "pty" | "sandbox" | "logs" | "problems" | "ledger" | "activity";
export type RightDockTab = "chat" | "topology" | "trajectory" | "threads";
export type SessionFilter = "all" | "attention" | "working" | "pinned";

export interface WorkbenchTab {
  id: string;
  kind: "route" | "file" | "diff";
  title: string;
  path: string;
  param?: string;
  content?: string;
  original?: string;
  modified?: string;
  readOnly?: boolean;
  dirty?: boolean;
  source?: string;
}

export interface WorkbenchStatusMeta {
  branch: string;
  activeModel: string;
  sandboxInUse: number;
  sandboxFree: number;
  sandboxCapacity: number;
}

export interface WorkbenchState {
  activitySection: ActivitySection;
  leftOpen: boolean;
  leftWide: boolean;
  bottomOpen: boolean;
  bottomTall: boolean;
  rightOpen: boolean;
  rightWide: boolean;
  bottomTab: BottomDrawerTab;
  rightTab: RightDockTab;
  sessionFilter: SessionFilter;
  pinnedAgentIds: string[];
  tabs: WorkbenchTab[];
  activeTabId: string;
  ptyTabIds: string[];
  activePtyTabId: string;
  selectedNodeId: string | null;
  orchestratorDraft: string;
  statusMeta: WorkbenchStatusMeta;
}

const STORAGE_PINNED = "aide_pinned_agents";

function loadPinnedAgents(): string[] {
  if (typeof localStorage === "undefined") return [];
  try {
    const raw = localStorage.getItem(STORAGE_PINNED);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

const initialTab: WorkbenchTab = {
  id: "route:/command",
  kind: "route",
  title: "Command Center",
  path: "/command",
};

let wbState: WorkbenchState = {
  activitySection: "control",
  leftOpen: true,
  leftWide: false,
  bottomOpen: false,
  bottomTall: false,
  rightOpen: false,
  rightWide: false,
  bottomTab: "pty",
  rightTab: "chat",
  sessionFilter: "all",
  pinnedAgentIds: loadPinnedAgents(),
  tabs: [initialTab],
  activeTabId: initialTab.id,
  ptyTabIds: ["pty-local-1"],
  activePtyTabId: "pty-local-1",
  selectedNodeId: null,
  orchestratorDraft: "",
  statusMeta: {
    branch: "-",
    activeModel: "-",
    sandboxInUse: 0,
    sandboxFree: 0,
    sandboxCapacity: 0,
  },
};

const wbListeners = new Set<() => void>();

function emitWb(): void {
  wbListeners.forEach((fn) => fn());
}

export function getWorkbenchState(): WorkbenchState {
  return wbState;
}

export function setWorkbenchState(patch: Partial<WorkbenchState>): void {
  wbState = { ...wbState, ...patch };
  emitWb();
}

export function selectActivitySection(section: ActivitySection): void {
  if (wbState.activitySection === section && wbState.leftOpen) {
    setWorkbenchState({ leftOpen: false });
    return;
  }
  setWorkbenchState({ activitySection: section, leftOpen: true });
}

export function setBottomTab(tab: BottomDrawerTab, ensureOpen = true): void {
  setWorkbenchState({ bottomTab: tab, bottomOpen: ensureOpen ? true : wbState.bottomOpen });
}

export function setRightTab(tab: RightDockTab, ensureOpen = true): void {
  setWorkbenchState({ rightTab: tab, rightOpen: ensureOpen ? true : wbState.rightOpen });
}

export function toggleLeftPanel(): void {
  setWorkbenchState({ leftOpen: !wbState.leftOpen });
}

export function toggleBottomPanel(): void {
  setWorkbenchState({ bottomOpen: !wbState.bottomOpen });
}

export function toggleRightPanel(): void {
  setWorkbenchState({ rightOpen: !wbState.rightOpen });
}

export function setSessionFilter(filter: SessionFilter): void {
  setWorkbenchState({ sessionFilter: filter });
}

export function togglePinnedAgent(agentId: string): void {
  const exists = wbState.pinnedAgentIds.includes(agentId);
  const next = exists
    ? wbState.pinnedAgentIds.filter((id) => id !== agentId)
    : [...wbState.pinnedAgentIds, agentId];
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_PINNED, JSON.stringify(next));
  }
  setWorkbenchState({ pinnedAgentIds: next });
}

export function openRouteTab(path: string, title: string, param?: string): void {
  const id = `route:${path}`;
  const existing = wbState.tabs.find((t) => t.id === id);
  if (existing) {
    const nextTabs = existing.param === param
      ? wbState.tabs
      : wbState.tabs.map((t) => (t.id === id ? { ...t, param } : t));
    setWorkbenchState({ tabs: nextTabs, activeTabId: id });
    return;
  }
  const tab: WorkbenchTab = { id, kind: "route", title, path, param };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id });
}

export function openFileTab(
  filePath: string,
  title: string,
  content: string,
  readOnly = true,
  source = "api",
): void {
  const id = `file:${filePath}`;
  const existing = wbState.tabs.find((t) => t.id === id);
  if (existing) {
    const nextTabs = wbState.tabs.map((t) =>
      t.id === id ? { ...t, content, readOnly, source } : t,
    );
    setWorkbenchState({ tabs: nextTabs, activeTabId: id });
    return;
  }
  const tab: WorkbenchTab = { id, kind: "file", title, path: filePath, content, readOnly, source };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id });
}

export function openDiffTab(
  filePath: string,
  title: string,
  original: string,
  modified: string,
): void {
  const id = `diff:${filePath}`;
  const existing = wbState.tabs.find((t) => t.id === id);
  if (existing) {
    const nextTabs = wbState.tabs.map((t) =>
      t.id === id ? { ...t, original, modified } : t,
    );
    setWorkbenchState({ tabs: nextTabs, activeTabId: id });
    return;
  }
  const tab: WorkbenchTab = { id, kind: "diff", title, path: filePath, original, modified };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id });
}

export function updateFileTabContent(tabId: string, content: string): void {
  setWorkbenchState({
    tabs: wbState.tabs.map((t) => (t.id === tabId ? { ...t, content, dirty: true } : t)),
  });
}

export function closeWorkbenchTab(tabId: string): void {
  if (wbState.tabs.length <= 1) return;
  const idx = wbState.tabs.findIndex((t) => t.id === tabId);
  if (idx === -1) return;
  const nextTabs = wbState.tabs.filter((t) => t.id !== tabId);
  const nextActive = wbState.activeTabId === tabId
    ? nextTabs[Math.max(0, idx - 1)].id
    : wbState.activeTabId;
  setWorkbenchState({ tabs: nextTabs, activeTabId: nextActive });
}

export function setActiveWorkbenchTab(tabId: string): void {
  if (!wbState.tabs.some((t) => t.id === tabId)) return;
  setWorkbenchState({ activeTabId: tabId });
}

export function addPtyTab(): string {
  const nextNum = wbState.ptyTabIds.length + 1;
  let id = `pty-local-${nextNum}`;
  while (wbState.ptyTabIds.includes(id)) {
    id = `pty-local-${Date.now().toString(36)}`;
  }
  setWorkbenchState({ ptyTabIds: [...wbState.ptyTabIds, id], activePtyTabId: id });
  return id;
}

export function removePtyTab(id: string): void {
  if (wbState.ptyTabIds.length <= 1) return;
  const next = wbState.ptyTabIds.filter((item) => item !== id);
  setWorkbenchState({
    ptyTabIds: next,
    activePtyTabId: wbState.activePtyTabId === id ? next[next.length - 1] : wbState.activePtyTabId,
  });
}

export function setActivePtyTab(id: string): void {
  if (wbState.ptyTabIds.includes(id)) {
    setWorkbenchState({ activePtyTabId: id });
  }
}

export function injectOrchestratorPrompt(prompt: string): void {
  setWorkbenchState({
    orchestratorDraft: prompt,
    rightOpen: true,
    rightTab: "chat",
  });
}

export function updateStatusMeta(patch: Partial<WorkbenchStatusMeta>): void {
  setWorkbenchState({ statusMeta: { ...wbState.statusMeta, ...patch } });
}

export function resetWorkbenchState(): void {
  wbState = {
    activitySection: "control",
    leftOpen: true,
    leftWide: false,
    bottomOpen: false,
    bottomTall: false,
    rightOpen: false,
    rightWide: false,
    bottomTab: "pty",
    rightTab: "chat",
    sessionFilter: "all",
    pinnedAgentIds: [],
    tabs: [initialTab],
    activeTabId: initialTab.id,
    ptyTabIds: ["pty-local-1"],
    activePtyTabId: "pty-local-1",
    selectedNodeId: null,
    orchestratorDraft: "",
    statusMeta: {
      branch: "-",
      activeModel: "-",
      sandboxInUse: 0,
      sandboxFree: 0,
      sandboxCapacity: 0,
    },
  };
  emitWb();
}

export function useWorkbenchStore(): WorkbenchState {
  return useSyncExternalStore(
    (cb) => {
      wbListeners.add(cb);
      return () => wbListeners.delete(cb);
    },
    getWorkbenchState,
    getWorkbenchState,
  );
}
