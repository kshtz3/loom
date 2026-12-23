import {
  Bot,
  FolderTree,
  GitBranch,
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

interface ActivityItem {
  id: ActivitySection;
  label: string;
  title: string;
  icon: ReactNode;
}

const ITEMS: ActivityItem[] = [
  { id: "control", label: "Command & Autopilot", title: "Command & Autopilot", icon: <LayoutDashboard size={18} /> },
  { id: "explorer", label: "Atlas Explorer", title: "Atlas Fast Explorer", icon: <FolderTree size={18} /> },
  { id: "agents", label: "Agents & Topology", title: "Control Room & Agents", icon: <Bot size={18} /> },
  { id: "git", label: "Git & Diffs", title: "Git & Diffs", icon: <GitBranch size={18} /> },
  { id: "quality", label: "Quality & Ledger", title: "Proof Ledger & Quality", icon: <ShieldCheck size={18} /> },
  { id: "tools", label: "Governance & Settings", title: "Governance & Tools", icon: <Settings2 size={18} /> },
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
      </div>

      <div className="wb-activity-group wb-activity-bottom">
        <button
          type="button"
          className={`wb-activity-btn ${leftOpen ? "active" : ""}`}
          aria-label="Toggle left sidebar"
          aria-pressed={leftOpen}
          title="Toggle Left Sidebar"
          onClick={toggleLeftPanel}
        >
          <PanelLeft size={17} />
        </button>
        <button
          type="button"
          className={`wb-activity-btn ${bottomOpen ? "active" : ""}`}
          aria-label="Toggle bottom drawer"
          aria-pressed={bottomOpen}
          title="Toggle Bottom Drawer"
          onClick={toggleBottomPanel}
        >
          <PanelBottom size={17} />
        </button>
        <button
          type="button"
          className={`wb-activity-btn ${rightOpen ? "active" : ""}`}
          aria-label="Toggle right AI dock"
          aria-pressed={rightOpen}
          title="Toggle Right AI Dock"
          onClick={toggleRightPanel}
        >
          <PanelRight size={17} />
        </button>
      </div>
    </aside>
  );
}
