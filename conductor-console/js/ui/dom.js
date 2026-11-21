// Safe DOM builder. Text always goes through text nodes (textContent); no innerHTML with data.

const BLOCKED_PROPS = new Set(["innerHTML", "outerHTML", "insertAdjacentHTML", "srcdoc"]);
const URL_ATTRS = new Set(["href", "src", "action", "formaction", "xlink:href"]);
const LIVE_PROPS = new Set(["value", "checked", "selected", "indeterminate"]);

function isAttrs(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value) && !(value instanceof Node);
}

function unsafeUrl(value) {
  return /^\s*(javascript|vbscript|data):/i.test(String(value)) && !/^\s*data:image\//i.test(String(value));
}

function setClass(el, value) {
  const list = Array.isArray(value) ? value.flat(Infinity) : [value];
  const names = list.filter((name) => typeof name === "string" && name.trim()).join(" ");
  if (names) el.className = names;
}

function setStyle(el, value) {
  if (typeof value === "string") {
    el.style.cssText = value;
    return;
  }
  for (const [key, val] of Object.entries(value || {})) {
    if (val === null || val === undefined || val === false) continue;
    if (key.startsWith("--") || key.includes("-")) el.style.setProperty(key, String(val));
    else el.style[key] = String(val);
  }
}

function setDataset(el, value) {
  for (const [key, val] of Object.entries(value || {})) {
    if (val !== null && val !== undefined && val !== false) el.dataset[key] = String(val);
  }
}

function setAttr(el, key, value) {
  if (BLOCKED_PROPS.has(key)) throw new Error(`h(): "${key}" is not allowed; pass children instead`);
  if (value === null || value === undefined || value === false) return;
  if (key === "class" || key === "className") return setClass(el, value);
  if (key === "style") return setStyle(el, value);
  if (key === "dataset") return setDataset(el, value);
  if (key.startsWith("on") && typeof value === "function") {
    el.addEventListener(key.slice(2).toLowerCase(), value);
    return;
  }
  if (key === "htmlFor") key = "for";
  if (LIVE_PROPS.has(key) && key in el) {
    el[key] = value;
    return;
  }
  if (value === true) return el.setAttribute(key, "");
  if (URL_ATTRS.has(key) && unsafeUrl(value)) return;
  el.setAttribute(key, String(value));
}

// Appends children to a node: Nodes as-is, strings and numbers as text nodes, arrays flattened,
// null, undefined and booleans skipped.
export function append(parent, ...children) {
  for (const child of children) {
    if (child === null || child === undefined || typeof child === "boolean") continue;
    if (Array.isArray(child)) append(parent, ...child);
    else if (child instanceof Node) parent.appendChild(child);
    else parent.appendChild(document.createTextNode(String(child)));
  }
  return parent;
}

// h("div", {class: "card", onClick: fn}, "text", h("span", null, 3)). attrs may be omitted.
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  if (isAttrs(attrs)) {
    for (const [key, value] of Object.entries(attrs)) setAttr(el, key, value);
  } else {
    children.unshift(attrs);
  }
  return append(el, ...children);
}

export function clear(node) {
  while (node && node.firstChild) node.removeChild(node.firstChild);
  return node;
}

// Replaces the node's children.
export function mount(node, ...children) {
  return append(clear(node), ...children);
}

// Text node helper for places that need an explicit node.
export function text(value) {
  return document.createTextNode(value === null || value === undefined ? "" : String(value));
}
