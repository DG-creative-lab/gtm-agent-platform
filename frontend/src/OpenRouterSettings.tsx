import { useState } from "react";
import { KeyRound, X } from "lucide-react";
import { beginOpenRouter, openRouterRequest } from "./api";
import type { OpenRouterSession } from "./openrouter-session";
import { Modal } from "./ui";
import "./openrouter.css";

export function OpenRouterSettings({
  session,
  checking,
  returnError,
  onChange,
  onClose,
}: {
  session: OpenRouterSession | null;
  checking: boolean;
  returnError: string;
  onChange: (value: OpenRouterSession | null) => void;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const disabled = busy || checking;
  const status = checking
    ? "Checking connection"
    : session
      ? "Connected"
      : "Disconnected";

  async function changeConnection() {
    setError("");
    setBusy(true);
    try {
      if (session) {
        await openRouterRequest("disconnect", session);
        onChange(null);
      } else {
        window.location.assign(await beginOpenRouter());
        return;
      }
    } catch (error) {
      setError((error as Error).message);
    }
    setBusy(false);
  }

  return (
    <Modal label="openrouter-title" busy={disabled} onClose={onClose}>
      <button
        className="modal-close icon-button openrouter-close"
        aria-label="Close OpenRouter settings"
        disabled={disabled}
        onClick={onClose}
      >
        <X size={18} />
      </button>
      <span className="modal-icon">
        <KeyRound size={20} />
      </span>
      <h2 id="openrouter-title">OpenRouter</h2>
      <div className="openrouter-settings">
        <p role="status">{status}</p>
        {session?.source === "oauth" ? (
          <>
            <dl className="openrouter-grant">
              <dt>Paid by</dt>
              <dd>Your OpenRouter account</dd>
              <dt>Credit limit</dt>
              <dd>
                {new Intl.NumberFormat("en-US", {
                  style: "currency",
                  currency: "USD",
                }).format(Number(session.credit_limit_usd))}{" "}
                USD
              </dd>
              <dt>Expires</dt>
              <dd>
                <time dateTime={session.expires_at}>
                  {new Date(session.expires_at!).toLocaleString()}
                </time>
              </dd>
              <dt>Default model</dt>
              <dd>{session.model?.name}</dd>
            </dl>
            <p>
              Disconnect removes the key from this workspace. To revoke it at
              OpenRouter, use your OpenRouter key settings.
            </p>
            <a
              href="https://openrouter.ai/settings/keys"
              target="_blank"
              rel="noopener noreferrer"
            >
              Manage keys on OpenRouter
            </a>
          </>
        ) : session ? (
          <p>
            Paid model use is billed to the account that supplied this local
            key.
          </p>
        ) : (
          <p>
            Authorize this workspace in OpenRouter using your own account. The
            connection can use up to $1 USD in OpenRouter credits and expires
            within one hour. Fixed framing is available without a connection.
          </p>
        )}
        {(error ?? returnError) && (
          <p role="alert" className="openrouter-error">
            {error ?? returnError}
          </p>
        )}
        <div className="openrouter-settings-actions">
          <button
            className={session ? "button secondary" : "button primary"}
            type="button"
            disabled={disabled}
            onClick={() => void changeConnection()}
          >
            {session ? "Disconnect" : "Connect OpenRouter"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
