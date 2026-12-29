import {
  Blocks,
  Bot,
  FolderTree,
  GitBranch,
  Globe,
  LayoutDashboard,
  PanelBottom,
  PanelLeft,
  PanelRight,
  Settings2,
  ShieldCheck,
} from "lucide-react";
import type { ReactNode } from "react";
import {
  selectActivitySection,
  toggleBottomPanel,
  toggleLeftPanel,
  toggleRightPanel,
  useWorkbenchStore,
  type ActivitySection,
} from "../core/workbench-store.ts";
import { navigate } from "../routes.ts";

interface ActivityItem {
  id: ActivitySection;
  label: string;
  title: string;
  icon: ReactNode;
}

const ITEMS: ActivityItem[] = [
  { id: "control", label: "Command & Autopilot", title: "Command & Autopilot", icon: <LayoutDashboard size={17} /> },
  { id: "explorer", label: "Atlas Explorer", title: "Explorer (Files, Outline, Timeline)", icon: <FolderTree size={17} /> },
  { id: "agents", label: "Agents & Topology", title: "Control Room & Agents", icon: <Bot size={17} /> },
  { id: "git", label: "Git & Diffs", title: "Source Control & Diffs", icon: <GitBranch size={17} /> },
  { id: "quality", label: "Quality & Ledger", title: "Proof Ledger & Quality", icon: <ShieldCheck size={17} /> },
  { id: "tools", label: "Governance & Settings", title: "Governance & All Surfaces", icon: <Settings2 size={17} /> },
];

export function ActivityBar() {
  const { activitySection, leftOpen, bottomOpen, rightOpen } = useWorkbenchStore();

  return (
    <aside className="wb-activity-bar" aria-label="Workbench Activity Bar">
      <div className="wb-activity-group">
        {ITEMS.map((item) => {
          const active = leftOpen && activitySection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`wb-activity-btn ${active ? "active" : ""}`}
              aria-label={item.label}
              aria-pressed={active}
              title={item.title}
              onClick={() => selectActivitySection(item.id)}
            >
              {item.icon}
            </button>
          );
        })}
        <button
          type="button"
          className="wb-activity-btn"
          aria-label="Browser Preview"
          title="Integrated Browser Preview"
          onClick={() => navigate("/browser")}
        >
          <Globe size={17} aria-hidden="true" />
        </button>
        <button
          type="button"
          className="wb-activity-btn"
          aria-label="Extensions"
          title="Extensions"
          onClick={() => window.dispatchEvent(new CustomEvent("loom:open-extensions-sidebar"))}
        >
          <Blocks size={17} aria-hidden="true" />
        </button>
      </div>

      <div className="wb-activity-group wb-activity-bottom">
        <button
          type="button"
          className={`wb-activity-btn ${leftOpen ? "active" : ""}`}
          aria-label="Toggle left sidebar"
          aria-pressed={leftOpen}
          title="Toggle Left Sidebar (Ctrl+B)"
          onClick={toggleLeftPanel}
        >
          <PanelLeft size={16} />
        </button>
        <button
          type="button"
          className={`wb-activity-btn ${bottomOpen ? "active" : ""}`}
          aria-label="Toggle bottom drawer"
          aria-pressed={bottomOpen}
          title="Toggle Bottom Panel (Ctrl+J)"
          onClick={toggleBottomPanel}
        >
          <PanelBottom size={16} />
        </button>
        <button
          type="button"
          className={`wb-activity-btn ${rightOpen ? "active" : ""}`}
          aria-label="Toggle right AI dock"
          aria-pressed={rightOpen}
          title="Toggle AI Chat (Ctrl+Alt+B)"
          onClick={toggleRightPanel}
        >
          <PanelRight size={16} />
        </button>
      </div>
    </aside>
  );
}
