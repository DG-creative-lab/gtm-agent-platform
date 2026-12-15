import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import IntakeWorkspace from "./IntakeWorkspace";
import {
  TesterWorkflowChanged,
  enableTesterWorkspace,
  loadTesterSession,
  loginTesterSession,
  logoutTesterSession,
} from "./workspace-transport";
import "./brand/tokens.css";
import "./styles.css";
import "./tester.css";
import "./brand/application.css";

enableTesterWorkspace();
function TesterWorkspace() {
  const [scope, setScope] = useState("");
  const [preparationEnabled, setPreparationEnabled] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [signingOut, setSigningOut] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const [notice, setNotice] = useState("");
  const accessCheck = useRef<AbortController | null>(null);
  const accessPaused = useRef(false);
  useEffect(() => {
    if (accessPaused.current) return;
    const controller = new AbortController();
    accessCheck.current = controller;
    loadTesterSession(controller.signal).then(
      (session) => {
        if (!controller.signal.aborted) {
          setScope(session.scope_id);
          setPreparationEnabled(session.preparation_enabled);
          setError("");
        }
      },
      (failure) => {
        if (!controller.signal.aborted) {
          setError(
            failure instanceof TesterWorkflowChanged
              ? failure.message
              : "Workspace access is unavailable. Sign in through your configured identity service, then retry. Original requests are kept for recovery.",
          );
        }
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);
  return (
    <main className="tester-workspace">
      <header className="page-heading">
        <p>Direct Acquisition / Tester workspace</p>
        <h1>
          {preparationEnabled
            ? "Company, brief and reviewed email preparation"
            : "Company and brief workspace"}
        </h1>
        <p>
          {preparationEnabled
            ? "Prepare a synthetic email package, review its exact subject and export it. Model generation and email delivery are unavailable."
            : "Save company facts and campaign briefs, then return to your saved work."}
        </p>
      </header>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <form
        action="/login"
        method="post"
        aria-label="Workspace sign-in"
        onSubmit={async (event) => {
          event.preventDefault();
          setSigningIn(true);
          try {
            await loginTesterSession();
          } catch (error) {
            setError((error as Error).message);
            setSigningIn(false);
          }
        }}
      >
        <button
          type="submit"
          className="button"
          disabled={signingOut || signingIn}
        >
          Sign in to workspace
        </button>
      </form>
      <button
        type="button"
        className="button quiet"
        disabled={signingOut || signingIn}
        onClick={async () => {
          accessPaused.current = true;
          accessCheck.current?.abort();
          setSigningOut(true);
          setError(
            "Workspace access is paused while sign-out is checked. Original requests are kept for recovery.",
          );
          try {
            await logoutTesterSession();
            setScope("");
            setError("");
            setNotice(
              "Signed out on this device. Original requests have been kept. Sign in to the original account to recover them.",
            );
          } catch (error) {
            setError((error as Error).message);
          } finally {
            setSigningOut(false);
          }
        }}
      >
        {signingOut ? "Signing out…" : "Sign out"}
      </button>
      <button
        type="button"
        disabled={signingOut || signingIn}
        className="button quiet"
        onClick={() => {
          accessPaused.current = false;
          setNotice("");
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
          <legend>Tester preparation workspace</legend>
          <IntakeWorkspace
            key={scope}
            active={!error}
            operatorModel={null}
            preparationEnabled={preparationEnabled}
          />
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
