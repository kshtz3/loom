import { CheckCircle2, XCircle } from "lucide-react";
import { fmtNum, shortId } from "../core/format.ts";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import {
  RULEBOOK_TIERS,
  type OrchestratorStatusRow,
  type PresetRow,
  type SkillProposalRow,
  type SkillRow,
} from "./governance-types.ts";

interface GovernanceSkillsTabProps {
  orchStatus: OrchestratorStatusRow | null;
  skills: SkillRow[];
  proposals: SkillProposalRow[];
  presets: PresetRow[];
  onToggleSkill: (skill: SkillRow) => Promise<void>;
  onDecideProposal: (id: string, action: "approve" | "reject") => Promise<void>;
}

export function GovernanceSkillsTab({
  orchStatus,
  skills,
  proposals,
  presets,
  onToggleSkill,
  onDecideProposal,
}: GovernanceSkillsTabProps) {
  return (
    <div className="stack">
      <Card
        title="5-Tier Rulebook & Assignment Compiler"
        sub={
          orchStatus?.policy_version
            ? `Active Policy Version: ${orchStatus.policy_version} | Model: ${orchStatus.model || "default"}`
            : "Immutable precedence hierarchy compiled before every Task Attempt"
        }
      >
        <div className="tier-stack">
          {RULEBOOK_TIERS.map((item) => (
            <div key={item.tier} className="tier-row">
              <Badge tone="violet">Tier {item.tier}</Badge>
              <div className="grow">
                <div className="title">{item.name}</div>
                <div className="meta">{item.summary}</div>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <div className="split">
        <Card title="Pinned Open Agent Skills" sub="License-gated and checksum-pinned SKILL.md bundles">
          {skills.length === 0 ? (
            <EmptyState title="No skills imported" how="Import Open Agent Skills packages via API or CLI." />
          ) : (
            <div className="list">
              {skills.map((sk) => (
                <div key={sk.id} className="item">
                  <div className="grow">
                    <div className="row">
                      <strong>{sk.name}</strong>
                      {sk.latest_version ? <Badge tone="muted">v{sk.latest_version}</Badge> : null}
                      {sk.license ? <Badge tone="info">{sk.license}</Badge> : null}
                    </div>
                    <div className="meta">{sk.description}</div>
                  </div>
                  <button
                    type="button"
                    className={`btn small ${sk.enabled ? "" : "primary"}`}
                    onClick={() => void onToggleSkill(sk)}
                  >
                    {sk.enabled ? "Disable" : "Enable"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </Card>

        <div className="stack">
          <Card title="Skill Promotion Proposals" sub="Pending version promotions awaiting governance review">
            {proposals.length === 0 ? (
              <EmptyState title="No pending skill proposals" />
            ) : (
              <div className="list">
                {proposals.map((prop) => (
                  <div key={prop.id} className="item">
                    <div className="grow">
                      <div className="title">{prop.skill_name} (v{prop.version})</div>
                      <div className="meta entity-id">sha256:{shortId(prop.checksum)}</div>
                    </div>
                    <div className="row">
                      <button
                        type="button"
                        className="btn primary small"
                        onClick={() => void onDecideProposal(prop.id, "approve")}
                      >
                        <CheckCircle2 size={12} /> Approve
                      </button>
                      <button
                        type="button"
                        className="btn danger small"
                        onClick={() => void onDecideProposal(prop.id, "reject")}
                      >
                        <XCircle size={12} /> Reject
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Role Model Presets" sub={`${presets.length} versioned preset(s)`}>
            {presets.length === 0 ? (
              <EmptyState title="No model presets defined" />
            ) : (
              <div className="list">
                {presets.map((pr) => (
                  <div key={pr.id} className="item">
                    <div className="grow">
                      <div className="title">{pr.name} (v{pr.version})</div>
                      <div className="meta">
                        Role: <span className="entity-id">{pr.role_id}</span> | Budget:{" "}
                        {fmtNum(pr.token_budget)} tokens | Skills: {pr.skill_ids?.length ?? 0}
                      </div>
                    </div>
                    <Badge tone="info">{pr.project_id || "global"}</Badge>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
