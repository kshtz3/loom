import { EmptyState } from "./shared.tsx";

export interface BrdSpec {
  problem_statement?: string;
  target_users?: string[];
  functional_requirements?: string[];
  non_functional_requirements?: string[];
  out_of_scope?: string[];
  success_criteria?: string[];
}

export interface SrsSpec {
  recommended_tech_stack?: Record<string, string>;
  system_requirements?: string[];
  api_requirements?: string[];
  data_requirements?: string[];
  non_functional_targets?: string[];
}

export interface SvsSpec {
  architecture_boundaries?: string[];
  contracts?: string[];
  security_invariants?: string[];
  verification_matrix?: Array<{ requirement?: string; verification_method?: string; expected_evidence?: string }>;
  four_gate_criteria?: Record<string, string>;
}

export interface MissionPlan {
  brd?: BrdSpec;
  srs?: SrsSpec;
  svs?: SvsSpec;
}

function SpecListBlock({ title, items }: { title: string; items?: string[] }) {
  if (!items || items.length === 0) return null;
  return (
    <div>
      <div className="spec-group-title">{title}</div>
      <ul className="spec-list">
        {items.map((item, idx) => (
          <li key={`${title}-${idx}`}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function BrdSection({ brd }: { brd: BrdSpec }) {
  return (
    <section className="spec-section">
      <h3>BRD (Business Requirements)</h3>
      {brd.problem_statement ? <p className="spec-statement">{brd.problem_statement}</p> : null}
      <SpecListBlock title="Functional Requirements" items={brd.functional_requirements} />
      <SpecListBlock title="Non-Functional Requirements" items={brd.non_functional_requirements} />
      <SpecListBlock title="Target Users" items={brd.target_users} />
      <SpecListBlock title="Success Criteria" items={brd.success_criteria} />
      <SpecListBlock title="Out of Scope" items={brd.out_of_scope} />
    </section>
  );
}

function SrsSection({ srs }: { srs: SrsSpec }) {
  const stackEntries = Object.entries(srs.recommended_tech_stack || {}).filter(([, val]) => Boolean(val));
  return (
    <section className="spec-section">
      <h3>SRS (Software Requirements)</h3>
      {stackEntries.length > 0 ? (
        <div>
          <div className="spec-group-title">Recommended Tech Stack</div>
          <div className="spec-kv-grid">
            {stackEntries.map(([key, val]) => (
              <div key={key} className="spec-kv-row">
                <span className="spec-kv-key">{key.replace(/_/g, " ")}</span>
                <span className="spec-kv-val">{val}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
      <SpecListBlock title="System Requirements" items={srs.system_requirements} />
      <SpecListBlock title="API Requirements" items={srs.api_requirements} />
      <SpecListBlock title="Data Requirements" items={srs.data_requirements} />
      <SpecListBlock title="Non-Functional Targets" items={srs.non_functional_targets} />
    </section>
  );
}

function SvsSection({ svs }: { svs: SvsSpec }) {
  const gateEntries = Object.entries(svs.four_gate_criteria || {}).filter(([, val]) => Boolean(val));
  return (
    <section className="spec-section">
      <h3>SVS (System Verification)</h3>
      <SpecListBlock title="Architecture Boundaries" items={svs.architecture_boundaries} />
      <SpecListBlock title="Contracts" items={svs.contracts} />
      <SpecListBlock title="Security Invariants" items={svs.security_invariants} />
      {svs.verification_matrix && svs.verification_matrix.length > 0 ? (
        <div>
          <div className="spec-group-title">Verification Matrix</div>
          <div className="spec-matrix">
            {svs.verification_matrix.map((row, idx) => (
              <div key={idx} className="spec-matrix-row">
                <strong>{row.requirement || `Check ${idx + 1}`}</strong>
                {row.verification_method ? <span className="muted">Method: {row.verification_method}</span> : null}
                {row.expected_evidence ? <span>Evidence: {row.expected_evidence}</span> : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}
      {gateEntries.length > 0 ? (
        <div>
          <div className="spec-group-title">Four-Gate Criteria</div>
          <div className="spec-kv-grid">
            {gateEntries.map(([gate, criteria]) => (
              <div key={gate} className="spec-kv-row">
                <span className="spec-kv-key">{gate.replace(/_/g, " ")}</span>
                <span className="spec-kv-val">{criteria}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}

export function SpecsInspectorPanel({ plan }: { plan?: MissionPlan }) {
  const brd = plan?.brd;
  const srs = plan?.srs;
  const svs = plan?.svs;
  if (!brd && !srs && !svs) {
    return (
      <EmptyState
        title="No BRD / SRS / SVS specs yet"
        how="Plan a mission to inspect generated BRD, SRS, and SVS artifacts."
      />
    );
  }
  return (
    <div className="specs-stack" aria-label="Mission specifications">
      {brd ? <BrdSection brd={brd} /> : null}
      {srs ? <SrsSection srs={srs} /> : null}
      {svs ? <SvsSection svs={svs} /> : null}
    </div>
  );
}
