import React from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "./brand/tokens.css";
import App from "./App";
import { openRouterConnection } from "./api";
import { takeOpenRouterCallback } from "./openrouter-session";
import "./styles.css";
import "./brand/application.css";
import "./historical-preview.css";

const callback = takeOpenRouterCallback();
// Start the callback once, outside React's development effect replay.
const providerReturn =
  callback === undefined
    ? undefined
    : callback
      ? openRouterConnection(callback).then(
          (connection) => ({ connection, error: "" }),
          (error: Error) => ({ connection: null, error: error.message }),
        )
      : Promise.resolve({
          connection: null,
          error: "OpenRouter authorization was not completed.",
        });

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App providerReturn={providerReturn} />
  </React.StrictMode>,
);
