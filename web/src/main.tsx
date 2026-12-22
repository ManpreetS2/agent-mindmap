import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Loaded before App: it sets the CSS layer order, ahead of React Flow's styles.
import "./styles/tailwind.css";
import { App } from "./App";
import "./styles/theme.css";
import "./styles/global.css";
import "./styles/graph.css";
import "./styles/responsive.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
