import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../css/tokens.css";
import "../css/base.css";
import "../css/components.css";
import "../css/views.css";
import "../css/workbench.css";
import "../css/chat-ide.css";
import { App } from "./app.tsx";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
