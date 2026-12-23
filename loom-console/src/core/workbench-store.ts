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
  savedContent?: string;
  original?: string;
  modified?: string;
  readOnly?: boolean;
  dirty?: boolean;
  source?: string;
  language?: string;
}

export interface EditorCursor {
  line: number;
  col: number;
}

export interface RevealRequest {
  path: string;
  line: number;
  nonce: number;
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
  localWorkspaceRoot: string;
  localWorkspaceName: string;
  editorCursor: EditorCursor;
  selectedAiProvider: string;
  selectedAiModel: string;
  aiSettingsOpen: boolean;
  splitDiffPath: string | null;
  fileNavHistory: string[];
  fileNavIndex: number;
  revealRequest: RevealRequest | null;
  statusMeta: WorkbenchStatusMeta;
}

const STORAGE_PINNED = "aide_pinned_agents";
const STORAGE_LOCAL_ROOT = "aide_local_workspace_root";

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

function loadLocalRoot(): string {
  if (typeof localStorage === "undefined") return "";
  return localStorage.getItem(STORAGE_LOCAL_ROOT) || "";
}

function basename(path: string): string {
  const clean = path.replace(/[\\/]+$/, "");
  const idx = Math.max(clean.lastIndexOf("/"), clean.lastIndexOf("\\"));
  return idx >= 0 ? clean.slice(idx + 1) : clean;
}

const initialTab: WorkbenchTab = {
  id: "route:/command",
  kind: "route",
  title: "Command Center",
  path: "/command",
};

function makeInitialState(preserveStorage = false): WorkbenchState {
  const root = preserveStorage ? loadLocalRoot() : "";
  return {
    activitySection: "control",
    leftOpen: true,
    leftWide: false,
    bottomOpen: false,
    bottomTall: false,
    rightOpen: true,
    rightWide: false,
    bottomTab: "pty",
    rightTab: "chat",
    sessionFilter: "all",
    pinnedAgentIds: preserveStorage ? loadPinnedAgents() : [],
    tabs: [initialTab],
    activeTabId: initialTab.id,
    ptyTabIds: ["pty-local-1"],
    activePtyTabId: "pty-local-1",
    selectedNodeId: null,
    orchestratorDraft: "",
    localWorkspaceRoot: root,
    localWorkspaceName: root ? basename(root) : "",
    editorCursor: { line: 1, col: 1 },
    selectedAiProvider: "",
    selectedAiModel: "",
    aiSettingsOpen: false,
    splitDiffPath: null,
    fileNavHistory: [initialTab.id],
    fileNavIndex: 0,
    revealRequest: null,
    statusMeta: {
      branch: "-",
      activeModel: "-",
      sandboxInUse: 0,
      sandboxFree: 0,
      sandboxCapacity: 0,
    },
  };
}

let wbState: WorkbenchState = makeInitialState(true);
const wbListeners = new Set<() => void>();

function emitWb(): void {
  wbListeners.forEach((fn) => fn());
}

function pushNavHistory(tabId: string): { fileNavHistory: string[]; fileNavIndex: number } {
  const current = wbState.fileNavHistory[wbState.fileNavIndex];
  if (current === tabId) {
    return { fileNavHistory: wbState.fileNavHistory, fileNavIndex: wbState.fileNavIndex };
  }
  const sliced = wbState.fileNavHistory.slice(0, wbState.fileNavIndex + 1);
  sliced.push(tabId);
  const capped = sliced.slice(-40);
  return { fileNavHistory: capped, fileNavIndex: capped.length - 1 };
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

export function setLocalWorkspace(root: string, name?: string): void {
  const cleanRoot = root.trim();
  if (typeof localStorage !== "undefined") {
    if (cleanRoot) localStorage.setItem(STORAGE_LOCAL_ROOT, cleanRoot);
    else localStorage.removeItem(STORAGE_LOCAL_ROOT);
  }
  setWorkbenchState({
    localWorkspaceRoot: cleanRoot,
    localWorkspaceName: name?.trim() || (cleanRoot ? basename(cleanRoot) : ""),
  });
}

export function setEditorCursor(line: number, col: number): void {
  if (wbState.editorCursor.line === line && wbState.editorCursor.col === col) return;
  setWorkbenchState({ editorCursor: { line, col } });
}

export function setAiModelSelection(provider: string, model: string): void {
  const nextModel = model.trim();
  setWorkbenchState({
    selectedAiProvider: provider.trim(),
    selectedAiModel: nextModel,
    statusMeta: {
      ...wbState.statusMeta,
      activeModel: nextModel || provider.trim() || wbState.statusMeta.activeModel,
    },
  });
}

export function setAiSettingsOpen(open: boolean): void {
  setWorkbenchState({ aiSettingsOpen: open });
}

export function setSplitDiffPath(path: string | null): void {
  setWorkbenchState({ splitDiffPath: path });
}

export function requestRevealLine(path: string, line: number): void {
  setWorkbenchState({
    revealRequest: { path, line: Math.max(1, line), nonce: Date.now() },
  });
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
  const nav = pushNavHistory(id);
  if (existing) {
    const nextTabs = existing.param === param
      ? wbState.tabs
      : wbState.tabs.map((t) => (t.id === id ? { ...t, param } : t));
    setWorkbenchState({ tabs: nextTabs, activeTabId: id, ...nav });
    return;
  }
  const tab: WorkbenchTab = { id, kind: "route", title, path, param };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id, ...nav });
}

export function openFileTab(
  filePath: string,
  title: string,
  content: string,
  readOnly = false,
  source = "local",
  language?: string,
): void {
  const id = `file:${filePath}`;
  const nav = pushNavHistory(id);
  const existing = wbState.tabs.find((t) => t.id === id);
  if (existing) {
    const nextTabs = wbState.tabs.map((t) =>
      t.id === id
        ? { ...t, content, savedContent: content, dirty: false, readOnly, source, language: language ?? t.language }
        : t,
    );
    setWorkbenchState({ tabs: nextTabs, activeTabId: id, editorCursor: { line: 1, col: 1 }, ...nav });
    return;
  }
  const tab: WorkbenchTab = {
    id,
    kind: "file",
    title,
    path: filePath,
    content,
    savedContent: content,
    readOnly,
    dirty: false,
    source,
    language,
  };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id, editorCursor: { line: 1, col: 1 }, ...nav });
}

export function openDiffTab(
  filePath: string,
  title: string,
  original: string,
  modified: string,
): void {
  const id = `diff:${filePath}`;
  const nav = pushNavHistory(id);
  const existing = wbState.tabs.find((t) => t.id === id);
  if (existing) {
    const nextTabs = wbState.tabs.map((t) =>
      t.id === id ? { ...t, original, modified } : t,
    );
    setWorkbenchState({ tabs: nextTabs, activeTabId: id, ...nav });
    return;
  }
  const tab: WorkbenchTab = { id, kind: "diff", title, path: filePath, original, modified };
  setWorkbenchState({ tabs: [...wbState.tabs, tab], activeTabId: id, ...nav });
}

export function updateFileTabContent(tabId: string, content: string): void {
  setWorkbenchState({
    tabs: wbState.tabs.map((t) =>
      t.id === tabId ? { ...t, content, dirty: content !== (t.savedContent ?? "") } : t,
    ),
  });
}

export function markFileTabSaved(tabId: string, savedContent: string): void {
  setWorkbenchState({
    tabs: wbState.tabs.map((t) =>
      t.id === tabId ? { ...t, content: savedContent, savedContent, dirty: false } : t,
    ),
  });
}

export function toggleFileTabReadOnly(tabId: string): void {
  setWorkbenchState({
    tabs: wbState.tabs.map((t) =>
      t.id === tabId ? { ...t, readOnly: !t.readOnly } : t,
    ),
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
  const nextHistory = wbState.fileNavHistory.filter((id) => id !== tabId);
  const safeHistory = nextHistory.length > 0 ? nextHistory : [nextActive];
  const nextIdx = Math.min(wbState.fileNavIndex, safeHistory.length - 1);
  setWorkbenchState({
    tabs: nextTabs,
    activeTabId: nextActive,
    splitDiffPath: wbState.splitDiffPath === tabId.replace(/^file:/, "") ? null : wbState.splitDiffPath,
    fileNavHistory: safeHistory,
    fileNavIndex: nextIdx,
  });
}

export function setActiveWorkbenchTab(tabId: string): void {
  if (!wbState.tabs.some((t) => t.id === tabId)) return;
  setWorkbenchState({ activeTabId: tabId, ...pushNavHistory(tabId) });
}

export function openFileAndNavigateBack(): void {
  if (wbState.fileNavIndex <= 0) return;
  let nextIdx = wbState.fileNavIndex - 1;
  while (nextIdx >= 0) {
    const candidate = wbState.fileNavHistory[nextIdx];
    if (wbState.tabs.some((t) => t.id === candidate)) {
      setWorkbenchState({ activeTabId: candidate, fileNavIndex: nextIdx });
      return;
    }
    nextIdx -= 1;
  }
}

export function openFileAndNavigateForward(): void {
  if (wbState.fileNavIndex >= wbState.fileNavHistory.length - 1) return;
  let nextIdx = wbState.fileNavIndex + 1;
  while (nextIdx < wbState.fileNavHistory.length) {
    const candidate = wbState.fileNavHistory[nextIdx];
    if (wbState.tabs.some((t) => t.id === candidate)) {
      setWorkbenchState({ activeTabId: candidate, fileNavIndex: nextIdx });
      return;
    }
    nextIdx += 1;
  }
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

export function createWorkbenchKeyHandler(onSaveActive: () => void): (e: KeyboardEvent) => void {
  return (e: KeyboardEvent) => {
    const mod = e.ctrlKey || e.metaKey;
    if (!mod) return;
    const key = e.key.toLowerCase();
    if (key === "b" && e.altKey && !e.shiftKey) {
      e.preventDefault();
      toggleRightPanel();
    } else if (key === "b" && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      toggleLeftPanel();
    } else if (key === "j" && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      toggleBottomPanel();
    } else if (key === "s" && !e.altKey && !e.shiftKey) {
      e.preventDefault();
      onSaveActive();
    }
  };
}

export function resetWorkbenchState(): void {
  wbState = makeInitialState(false);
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
