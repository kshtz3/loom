// Messages view: queued and dead-lettered messages with ack/send actions.
// GET|POST /api/messages, POST /api/messages/{id}/ack.
import { get, post } from "../core/api.js";
import { messageStatus, relTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

const LIST_CAP = 200;

function messageRow(message) {
  const st = messageStatus(message.status);
  const ack = String(message.status || "") === "queued";
  const actions = [];
  if (ack) {
    const b = h("button", { class: "btn small", type: "button" }, "Ack");
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await post(`/api/messages/${Number(message.id)}/ack`);
        load();
        toast(`Message ${String(message.id)} acknowledged.`, "good");
      } catch (err) {
        b.disabled = false;
        toast(`Could not ack message: ${err.message || err}`, "bad");
      }
    });
    actions.push(b);
  }
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" },
        h("a", { href: `#/messages/${encodeURIComponent(String(message.id))}` },
          message.summary || String(message.id))),
      h("div", { class: "meta" },
        h("span", { class: ["badge", st.cls] }, st.label),
        message.recipient ? h("span", null, ` · To: ${message.recipient}`) : null,
        h("span", { class: "muted small" }, ` · ${relTime(message.created_at)}`))),
    h("div", { class: "entity-actions" }, ...actions));
}

export async function render(root, params) {
  const query = params && params.query ? params.query : {};
  mount(root, loading("Loading messages..."));

  async function load() {
    try {
      const list = await get("/api/messages", {
        recipient: query.recipient || undefined,
        project_id: query.project_id || undefined,
        status: query.status || undefined,
        limit: LIST_CAP,
      });
      const messages = Array.isArray(list) ? list : [];
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Messages"),
              h("p", null, "Agent mailbox. Ack queued messages or send a new one to an agent."))),
          h("div", { class: "card" },
            messages.length
              ? h("div", { class: "list" }, messages.map(messageRow))
              : emptyState("No messages match.", "Messages appear when the orchestrator or an agent sends one."))));
    } catch (err) {
      mount(root, errorState(`Could not load messages: ${err.message || err}`));
    }
  }

  await load();
  return () => {};
}

function navigate(target) {
  if (typeof location !== "undefined") location.hash = target;
}