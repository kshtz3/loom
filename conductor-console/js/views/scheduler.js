// Scheduler view: scheduler jobs with outcomes and a "Run now" action.
// GET /api/scheduler/jobs, PATCH /api/scheduler/jobs/{name},
// POST /api/scheduler/jobs/{name}/run.
import { get, patch, post } from "../core/api.js";
import { humanize, jobOutcome, relTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

export async function render(root, params) {
  mount(root, loading("Loading scheduler jobs..."));

  async function load() {
    try {
      const data = await get("/api/scheduler/jobs");
      const jobs = Array.isArray(data && data.jobs) ? data.jobs : [];
      const lastTick = data && data.last_tick_age_seconds;
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Scheduler"),
              h("p", null, "Background jobs the scheduler dispatches. Run a job now or toggle its pause state."))),
          h("div", { class: "stats" },
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Jobs"),
              h("span", { class: "value" }, String(jobs.length)) ),
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Last tick"),
              h("span", { class: "value" },
                lastTick === null || lastTick === undefined ? "—" : `${Math.round(Number(lastTick))}s ago` ))),
          h("div", { class: "card" },
            jobs.length
              ? h("div", { class: "list" }, jobs.map(jobRow))
              : emptyState("No scheduler jobs yet.", "Jobs are registered by the scheduler on startup."))));
    } catch (err) {
      mount(root, errorState(`Could not load scheduler jobs: ${err.message || err}`));
    }
  }

  await load();
  return () => {};

  function jobRow(job) {
    const name = String(job.name || "");
    const paused = Boolean(job.paused);
    const running = Boolean(job.running);
    const outcome = jobOutcome(job);
    const toggle = h("button", {
      class: "btn small", type: "button",
      disabled: running,
      onClick: async () => {
        toggle.disabled = true;
        try {
          await patch(`/api/scheduler/jobs/${encodeURIComponent(name)}`, { paused: !paused });
          load();
          toast(`Job ${name} ${paused ? "resumed" : "paused"}.`, "good");
        } catch (err) {
          toggle.disabled = false;
          toast(`Could not update job ${name}: ${err.message || err}`, "bad");
        }
      } }, paused ? "Resume" : "Pause");
    const run = h("button", {
      class: "btn small", type: "button",
      disabled: running,
      onClick: async () => {
        run.disabled = true;
        try {
          await post(`/api/scheduler/jobs/${encodeURIComponent(name)}/run`);
          load();
          toast(`Job ${name} started.`, "good");
        } catch (err) {
          run.disabled = false;
          toast(`Could not run job ${name}: ${err.message || err}`, "bad");
        }
      } }, "Run now");
    return h("div", { class: "item" },
      h("div", { class: "grow" },
        h("div", { class: "title" }, name || "—"),
        h("div", { class: "meta" },
          h("span", { class: ["badge", outcome.cls] }, outcome.label),
          running ? h("span", { class: "badge b-warn" }, "Running") : null,
          paused ? h("span", { class: "badge b-muted" }, "Paused") : null,
          h("span", { class: "muted small" }, ` · Next: ${relTime(job.next_run_at || null)}`))),
      h("div", { class: "entity-actions" }, toggle, run));
  }
}