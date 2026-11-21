// Token gate: asks for the API token when none is stored or after the API rejects it.
// Only one prompt is open at a time; concurrent callers share the same pending promise.
import { get, getToken, setToken, ApiError } from "../core/api.js";
import { promptText } from "../ui/modal.js";

const DEFAULT_HELP = "Use CONDUCTOR_API_TOKEN from .env. It is stored in this browser only.";
const REJECTED_HELP = "The API rejected that token. Check CONDUCTOR_API_TOKEN in .env and try again.";

let pending = null;

// True when the stored token is accepted. Network and server errors count as accepted, because
// they say nothing about the token and the health pills already show the outage.
export async function tokenWorks() {
  if (!getToken()) return false;
  try {
    await get("/api/meta");
    return true;
  } catch (err) {
    return !(err instanceof ApiError && err.status === 401);
  }
}

async function askUntilAccepted() {
  let help = DEFAULT_HELP;
  for (;;) {
    const value = await promptText({
      title: "Connect to Conductor",
      label: "API token",
      secret: true,
      dismissible: false,
      submitLabel: "Connect",
      help,
    });
    if (!value) continue;
    setToken(value);
    if (await tokenWorks()) return;
    help = REJECTED_HELP;
  }
}

async function gate() {
  if (await tokenWorks()) return false;
  await askUntilAccepted();
  return true;
}

// Resolves true when a new token was entered, false when the stored token already works.
export function requireToken() {
  if (!pending) {
    pending = gate().finally(() => {
      pending = null;
    });
  }
  return pending;
}

// True while a token check or prompt is in progress.
export function tokenGateBusy() {
  return pending !== null;
}
