import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import IntakeWorkspace from "./IntakeWorkspace";
import {
  enableTesterWorkspace,
  loadTesterSession,
} from "./workspace-transport";
import "./brand/tokens.css";
import "./styles.css";
import "./tester.css";
import "./brand/application.css";

enableTesterWorkspace();
function TesterWorkspace() {
  const [scope, setScope] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    loadTesterSession().then(
      (session) => {
        if (active) {
          setScope(session.scope_id);
          setError("");
        }
      },
      () => {
        if (active) {
          setError(
            "Workspace access is unavailable. Sign in through your configured identity service, then retry. Original requests are kept for recovery.",
          );
        }
      },
    );
    return () => {
      active = false;
    };
  }, [attempt]);
  return (
    <main className="tester-workspace">
      <header className="page-heading">
        <p>Direct Acquisition / Tester workspace</p>
        <h1>Company, brief and reviewed email preparation</h1>
        <p>
          Prepare a synthetic email package, review its exact subject and export
          it. Model generation and email delivery are unavailable.
        </p>
      </header>
      {error && <p role="alert">{error}</p>}
      <button
        className="button quiet"
        onClick={() => {
          setAttempt((n) => n + 1);
        }}
      >
        Check workspace access
      </button>
      {scope ? (
        <fieldset
          disabled={!!error}
          hidden={!!error}
          aria-label="Tester preparation workspace"
        >
          <IntakeWorkspace key={scope} active={!error} operatorModel={null} />
        </fieldset>
      ) : (
        <p role="status">Waiting for a current workspace session.</p>
      )}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <TesterWorkspace />
  </React.StrictMode>,
);
