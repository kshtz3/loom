import type { ReactNode } from "react";
import { AlertTriangle, X } from "lucide-react";
import type { ToastItem } from "../core/store.ts";
/** Ref callback that focuses an element once when it mounts. Stable identity, so React calls it only on mount. */
export function focusOnMount(el: HTMLElement | null): void {
  el?.focus();
}

export function Badge({
  children,
  tone = "info",
}: {
  children: ReactNode;
  tone?: "good" | "warn" | "bad" | "info" | "violet" | "muted";
}) {
  return <span className={`badge b-${tone}`}>{children}</span>;
}

export function GaugeRing({ percent, label }: { percent: number; label?: string }) {
  const clamped = Math.max(0, Math.min(100, Math.round(percent)));
  const r = 22;
  const c = 2 * Math.PI * r;
  const offset = c - (clamped / 100) * c;
  return (
    <svg className="gauge-ring" viewBox="0 0 56 56" aria-label={label || `${clamped}%`}>
      <circle className="gauge-track" cx="28" cy="28" r={r} />
      <circle
        className="gauge-fill"
        cx="28"
        cy="28"
        r={r}
        strokeDasharray={`${c} ${c}`}
        strokeDashoffset={offset}
      />
      <text className="gauge-text" x="28" y="28">
        {clamped}%
      </text>
    </svg>
  );
}

export function KpiCard({
  label,
  value,
  hint,
  percent,
}: {
  label: string;
  value: string | number;
  hint?: string;
  percent?: number;
}) {
  const clamped = percent !== undefined ? Math.max(0, Math.min(100, Math.round(percent))) : null;
  return (
    <section className="card kpi-card">
      <div className="kpi">
        <span className="label">{label}</span>
        <div className="kpi-value-row">
          <span className="value">{value}</span>
          {clamped !== null ? <span className="kpi-pct">{clamped}%</span> : null}
        </div>
        {clamped !== null ? (
          <progress className="progress-meter slim" value={clamped} max={100} aria-label={label} />
        ) : null}
        {hint ? <span className="hint">{hint}</span> : null}
      </div>
    </section>
  );
}

export function Card({
  title,
  sub,
  actions,
  children,
  className = "",
}: {
  title: string;
  sub?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className}`.trim()}>
      <div className="card-head">
        <div>
          <h2>{title}</h2>
          {sub ? <p className="sub">{sub}</p> : null}
        </div>
        {actions ? <div className="row">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function LoadingState({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="error-state" role="alert">
      <AlertTriangle size={16} aria-hidden="true" />
      <span className="grow">{message}</span>
      {onRetry ? (
        <button className="btn small" type="button" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({ title, how }: { title: string; how?: string }) {
  return (
    <div className="empty">
      <div>{title}</div>
      {how ? <span className="how">{how}</span> : null}
    </div>
  );
}

export function Modal({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="card modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-head">
          <h2>{title}</h2>
          <button className="btn ghost small" type="button" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Drawer({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <>
      <div className="drawer-backdrop" role="presentation" onClick={onClose} />
      <aside className="card drawer" role="dialog" aria-modal="true" aria-label={title}>
        <div className="drawer-head">
          <h2>{title}</h2>
          <button className="btn ghost small" type="button" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        {children}
      </aside>
    </>
  );
}

export function ToastStack({ toasts }: { toasts: ToastItem[] }) {
  if (!toasts.length) return null;
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>
          {t.message}
        </div>
      ))}
    </div>
  );
}
