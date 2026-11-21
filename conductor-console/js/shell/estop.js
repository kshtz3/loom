// Emergency_Stop button and the #estop-banner. The banner is visible on every view while the
// stop is active. Toggling always asks for confirmation first.
import { post } from "../core/api.js";
import { get as storeGet, set as storeSet, loadSnapshot } from "../core/store.js";
import { confirmAction } from "../ui/modal.js";
import { toast } from "../ui/toast.js";

let busy = false;

export function estopActive(status) {
  return Boolean(status && status.emergency_stop);
}

// Updates the button text, pressed state and the banner from the status payload.
export function renderEstop(button, banner, status) {
  const active = estopActive(status);
  if (banner) banner.hidden = !active;
  if (!button) return;
  button.textContent = active ? "Release emergency stop" : "Emergency stop";
  button.classList.toggle("on", active);
  button.setAttribute("aria-pressed", active ? "true" : "false");
  button.disabled = busy;
}

function confirmToggle(activate) {
  if (activate) {
    return confirmAction({
      title: "Activate emergency stop",
      target: "All projects: stop dispatching new work",
      verb: "Activate emergency stop",
      detail: "No new runs or IDE assignments start. Running work continues until it finishes.",
    });
  }
  return confirmAction({
    title: "Release emergency stop",
    target: "All projects: resume dispatching work",
    verb: "Release emergency stop",
    detail: "The dispatcher resumes on its next tick.",
    danger: false,
  });
}

async function toggle(button, banner) {
  const activate = !estopActive(storeGet("status"));
  if (!(await confirmToggle(activate))) return;
  busy = true;
  renderEstop(button, banner, storeGet("status"));
  try {
    const result = await post("/api/system/emergency-stop", { active: activate });
    const active = Boolean(result && result.emergency_stop);
    storeSet("status", { ...(storeGet("status") || {}), emergency_stop: active });
    toast(active ? "Emergency stop activated" : "Emergency stop released", active ? "warn" : "good");
  } catch (err) {
    toast(`Emergency stop change failed: ${err.message || err}`, "bad");
  } finally {
    busy = false;
    renderEstop(button, banner, storeGet("status"));
    loadSnapshot();
  }
}

export function wireEstop(button, banner) {
  if (!button) return;
  button.addEventListener("click", () => {
    if (!busy) toggle(button, banner);
  });
}
