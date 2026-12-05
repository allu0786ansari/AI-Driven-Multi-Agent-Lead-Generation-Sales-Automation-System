import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";
import { installMonitoring } from "./lib/monitoring";
import { registerServiceWorker } from "./lib/push";
import { applySavedTheme } from "./lib/theme";

applySavedTheme(); // Week 14: no flash of the wrong theme
installMonitoring(); // Week 14: errors and page-load speed to the server

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

registerServiceWorker();
