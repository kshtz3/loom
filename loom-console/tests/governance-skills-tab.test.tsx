// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import { GovernanceSkillsTab } from "../src/views/governance-skills-tab.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("GovernanceSkillsTab (9.14)", () => {
  it("renders empty states cleanly when no skills, proposals, or presets exist", () => {
    render(
      <GovernanceSkillsTab
        orchStatus={null}
        skills={[]}
        proposals={[]}
        presets={[]}
        onToggleSkill={vi.fn()}
        onDecideProposal={vi.fn()}
      />,
    );
    expect(screen.getByText("No skills imported")).toBeTruthy();
    expect(screen.getByText("No pending skill proposals")).toBeTruthy();
    expect(screen.getByText("No model presets defined")).toBeTruthy();
  });

  it("renders skills, proposals, presets, and fires toggle/decision callbacks", async () => {
    const onToggleSkill = vi.fn().mockResolvedValue(undefined);
    const onDecideProposal = vi.fn().mockResolvedValue(undefined);
    const skill = {
      id: "sk_1",
      name: "loom-alembic-head-guard",
      description: "Validates single linear Alembic head.",
      latest_version: "1.2.0",
      license: "MIT",
      enabled: true,
    };
    render(
      <GovernanceSkillsTab
        orchStatus={{ policy_version: "v5", model: "nvidia/nemotron-3.5-super-vl-120b-a12b" }}
        skills={[skill]}
        proposals={[
          {
            id: "prop_1",
            skill_name: "loom-alembic-head-guard",
            version: "1.3.0",
            checksum: "abcdef0123456789abcdef0123456789",
            status: "pending",
          },
        ]}
        presets={[
          {
            id: "pre_1",
            name: "architect-nemotron",
            role_id: "role_architecture",
            token_budget: 16000,
            skill_ids: ["sk_1"],
            project_id: "loom",
            version: 2,
          },
        ]}
        onToggleSkill={onToggleSkill}
        onDecideProposal={onDecideProposal}
      />,
    );

    expect(screen.getByText(/Active Policy Version: v5/)).toBeTruthy();
    expect(screen.getByText("MIT")).toBeTruthy();
    expect(screen.getByText("v1.2.0")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    expect(onToggleSkill).toHaveBeenCalledWith(skill);

    fireEvent.click(screen.getByRole("button", { name: /Approve/i }));
    expect(onDecideProposal).toHaveBeenCalledWith("prop_1", "approve");

    fireEvent.click(screen.getByRole("button", { name: /Reject/i }));
    expect(onDecideProposal).toHaveBeenCalledWith("prop_1", "reject");
  });
});
