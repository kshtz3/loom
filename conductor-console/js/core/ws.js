// Event_Stream client for the Conductor console.
// Connects to ws(s)://<location.host>/ws/events, authenticates with the
// stored token, resumes after the last seen event id and reconnects with
// exponential backoff. Connection state is kept in the store under
// "connection": connecting, live, reconnecting, offline or unauthorized.

import { getToken, UNAUTHORIZED_EVENT } from "./api.js";
import { set, get, emit, advanceEventId, loadSnapshot } from "./store.js";

export const WS_PATH = "/ws/events";
export const CLOSE_UNAUTHORIZED = 4401;
export const MAX_DELAY_MS = 30000;
export const BASE_DELAY_MS = 1000;

let socket = null;
let attempt = 0;
let timer = null;
let running = false;

// Reconnect delay in milliseconds: 1 s doubling per attempt, capped at 30 s.
export function backoffDelay(attempt) {
  const n = Math.max(0, Math.floor(Number(attempt) || 0));
  if (n >= 15) return MAX_DELAY_MS;
  return Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** n);
}

export function streamUrl(loc = globalThis.location) {
  const scheme = loc && loc.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${loc.host}${WS_PATH}`;
}

function clearTimer() {
  if (timer !== null) {
    clearTimeout(timer);
    timer = null;
  }
}

function detach(ws) {
  if (!ws) return;
  ws.onopen = null;
  ws.onmessage = null;
  ws.onerror = null;
  ws.onclose = null;
}

function closeSocket() {
  const ws = socket;
  socket = null;
  detach(ws);
  if (ws && ws.readyState <= 1) {
    try {
      ws.close(1000, "client stop");
    } catch {
      // Already closing; nothing to do.
    }
  }
}

function notifyUnauthorized() {
  try {
    const detail = { source: "ws", code: CLOSE_UNAUTHORIZED };
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT, { detail }));
  } catch {
    // No window (non-browser check); ignore.
  }
}

function onHello() {
  attempt = 0;
  set("connection", "live");
  loadSnapshot();
}

function handleMessage(raw) {
  let msg;
  try {
    msg = JSON.parse(raw);
  } catch {
    return;
  }
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "hello") onHello();
  else if (msg.type === "event" && msg.event) {
    advanceEventId(msg.event.id);
    emit("event", msg.event);
  } else if (msg.type === "signal") {
    emit("signal", { kind: msg.kind, data: msg.data || {} });
  }
  // "ping" and "error" need no handling; 4401 close follows "error".
}

function isOffline() {
  const nav = globalThis.navigator;
  return Boolean(nav && nav.onLine === false);
}

function scheduleReconnect() {
  if (!running) return;
  clearTimer();
  set("connection", isOffline() ? "offline" : "reconnecting");
  const delay = backoffDelay(attempt);
  attempt += 1;
  timer = setTimeout(() => {
    timer = null;
    connect();
  }, delay);
}

function handleClose(ws, event) {
  if (ws !== socket) return;
  socket = null;
  detach(ws);
  if (event && event.code === CLOSE_UNAUTHORIZED) {
    running = false;
    clearTimer();
    set("connection", "unauthorized");
    notifyUnauthorized();
    return;
  }
  scheduleReconnect();
}

function sendHandshake(ws) {
  const after = Number(get("lastEventId")) || 0;
  try {
    ws.send(JSON.stringify({ token: getToken(), after }));
  } catch {
    // The close handler schedules the retry.
  }
}

function connect() {
  if (!running) return;
  if (!getToken()) {
    running = false;
    set("connection", "unauthorized");
    return;
  }
  let ws;
  try {
    ws = new WebSocket(streamUrl());
  } catch {
    scheduleReconnect();
    return;
  }
  socket = ws;
  ws.onopen = () => sendHandshake(ws);
  ws.onmessage = (event) => {
    if (ws === socket) handleMessage(event.data);
  };
  ws.onerror = () => {
    // Errors are always followed by a close event.
  };
  ws.onclose = (event) => handleClose(ws, event);
}

// Starts the stream. Calling start() while running is a no-op.
export function start() {
  if (running) return;
  running = true;
  attempt = 0;
  clearTimer();
  set("connection", "connecting");
  connect();
}

// Stops the stream and cancels any pending reconnect.
export function stop() {
  running = false;
  clearTimer();
  closeSocket();
  set("connection", "offline");
}

// Reconnects from scratch, for example after the token changes.
export function restart() {
  running = false;
  clearTimer();
  closeSocket();
  start();
}

export function isRunning() {
  return running;
}

export default { start, stop, restart, backoffDelay, streamUrl, isRunning };
