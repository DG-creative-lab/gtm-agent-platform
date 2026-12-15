// The tester entry point installs this transport before mounting existing forms.
// Browser-visible identity is never authority. Every native command is checked server-side.
type TesterSession = {
  scope_id: string;
  store_id: string;
  actor: string;
  csrf_token: string;
  preparation_enabled: boolean;
};
export class TesterWorkflowChanged extends Error {}

let tester = false;
let session: TesterSession | null = null;
let sessionGeneration = 0;
export const testerWorkspace = () => tester;
export function enableTesterWorkspace() {
  tester = true;
}
export const workspaceKey = (key: string) => (tester ? `tester:${key}` : key);
export function workspaceBinding(): { scope_id?: string } {
  if (!tester) return {};
  if (!session)
    throw new Error("Confirm your workspace session before continuing.");
  return { scope_id: session.scope_id };
}
export function assertWorkspaceBinding(value: { scope_id?: string }) {
  if (
    tester
      ? !session || value.scope_id !== session.scope_id
      : value.scope_id !== undefined
  )
    throw new Error(
      "Restore the original workspace and account before retrying. The original request has been kept.",
    );
}
export const workspaceActor = (fallback: string) =>
  tester ? session?.actor : fallback;
export async function loadTesterSession(
  signal?: AbortSignal,
): Promise<TesterSession> {
  const generation = ++sessionGeneration;
  const response = await fetch("/api/tester/session", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: "{}",
    signal,
  });
  const value = await response.json();
  signal?.throwIfAborted();
  if (generation !== sessionGeneration)
    throw new DOMException(
      "Workspace access check was superseded.",
      "AbortError",
    );
  if (!response.ok)
    throw new Error(
      response.status === 401
        ? "Your session is unavailable. Sign in through the configured identity service, then retry."
        : "Workspace access is unavailable. Keep any original requests and retry.",
    );
  if (
    typeof value.preparation_enabled !== "boolean" ||
    ![value.scope_id, value.store_id, value.actor, value.csrf_token].every(
      (s) => typeof s === "string" && s.length > 0,
    )
  )
    throw new Error("The workspace session could not be verified.");
  if (
    session &&
    (value.scope_id !== session.scope_id ||
      value.store_id !== session.store_id ||
      value.actor !== session.actor)
  )
    throw new Error(
      "The workspace or account changed. Reload before continuing. Original requests have been kept.",
    );
  if (session && value.preparation_enabled !== session.preparation_enabled)
    throw new TesterWorkflowChanged(
      "The available workspace workflow changed. Reload before continuing. Original requests have been kept.",
    );
  session = value;
  return value;
}
export async function loginTesterSession(): Promise<void> {
  const response = await fetch("/login", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new Error(
      "Sign-in is unavailable. Keep original requests and try again.",
    );
  const value = await response.json();
  if (
    typeof value.authorization_url !== "string" ||
    value.authorization_url.length > 8192
  )
    throw new Error("The identity handoff could not be verified.");
  const destination = new URL(value.authorization_url);
  if (
    destination.protocol !== "https:" ||
    destination.username ||
    destination.password ||
    destination.hash
  )
    throw new Error("The identity handoff could not be verified.");
  location.assign(destination.href);
}

// Identity logout remains available even when native workspace permission was revoked.
// This uses the BFF's own current CSRF, never a cached permission or browser token.
export async function logoutTesterSession(): Promise<void> {
  sessionGeneration++;
  let csrf = session?.csrf_token;
  if (!csrf) {
    const current = await fetch("/session", {
      credentials: "same-origin",
      redirect: "error",
      cache: "no-store",
    });
    if (current.status !== 401) {
      if (!current.ok)
        throw new Error(
          "Sign-out could not be confirmed. Retry sign-out before leaving this device.",
        );
      const value = await current.json();
      if (typeof value.csrf_token !== "string" || !value.csrf_token)
        throw new Error(
          "Sign-out could not be confirmed. Retry sign-out before leaving this device.",
        );
      csrf = value.csrf_token;
    }
  }
  // A missing current session can still have a pending sign-in cookie. Only
  // the BFF can cancel that lineage and acknowledge local closure.

  const result = await fetch("/logout", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    headers: csrf ? { "X-CSRF-Token": csrf } : {},
  });
  if (result.status === 403) {
    // A different tab may have replaced the HttpOnly cookie. Discard only
    // stale CSRF so an explicit retry can resolve current identity proof.
    // Keep the original product binding and pending native requests frozen.
    if (session) session = { ...session, csrf_token: "" };
    throw new Error(
      "Your session changed. Retry sign-out to confirm the current session.",
    );
  }
  if (
    result.status !== 204 &&
    result.headers.get("X-Session-State") !== "closed"
  )
    throw new Error(
      "Sign-out could not be confirmed. Retry sign-out before leaving this device.",
    );
  session = null;
}

function route(
  url: URL,
  method: string,
  payload: unknown,
): [string, Record<string, unknown>] {
  const p = url.pathname.split("/").filter(Boolean).map(decodeURIComponent),
    q = url.searchParams;
  const id = p[3];
  if (p[0] !== "api" || p[1] !== "intake")
    throw new Error("This operation is unavailable in the tester workspace.");
  if (["companies", "briefs"].includes(p[2])) {
    if (method === "POST" && p.length === 3)
      return [p[2] + ".save", { payload }];
    if (method === "GET" && p.length === 3)
      return [
        p[2] + ".list",
        {
          after_id: q.get("after_id") ?? "",
          limit: Number(q.get("limit") ?? 50),
        },
      ];
    if (method === "GET" && p.length === 4)
      return [
        p[2] + ".get",
        { id, revision: q.has("revision") ? Number(q.get("revision")) : null },
      ];
  }
  if (p[2] === "contexts") {
    if (method === "POST" && p.length === 3)
      return ["contexts.confirm", { payload }];
    if (method === "GET" && p.length === 3)
      return ["contexts.history", { brief_id: q.get("brief_id") }];
    if (method === "GET" && p.length === 4 && id === "preview")
      return [
        "contexts.preview",
        {
          brief_id: q.get("brief_id"),
          brief_revision: Number(q.get("revision")),
        },
      ];
    if (method === "GET" && p.length === 5 && id === "requests")
      return ["contexts.request", { request_id: p[4] }];
  }
  if (p[2] === "emails") {
    if (
      method === "POST" &&
      p.length === 4 &&
      ["prepare", "decision", "revoke", "export"].includes(id)
    )
      return ["emails." + id, { payload }];
    if (method === "GET" && p.length === 4 && id === "eligibility")
      return [
        "emails.eligibility",
        { context_request_id: q.get("context_request_id") },
      ];
    if (method === "GET" && p.length === 5 && id === "requests")
      return ["emails.view", { request_id: p[4] }];
    if (method === "GET" && p.length === 6 && id === "commands")
      return ["emails.receipt", { operation: p[4], request_id: p[5] }];
    if (method === "GET" && p.length === 5 && id === "exports")
      return [
        "emails.download",
        { request_id: p[4], subject_id: q.get("subject_id") },
      ];
  }
  throw new Error(
    "This operation is unavailable in the tester workspace. Model generation and delivery are disabled.",
  );
}
export async function workspaceFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  if (!tester) return fetch(path, init);
  if (!session)
    throw new Error("Confirm your workspace session before continuing.");
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin)
    throw new Error("Use the same workspace origin.");
  const method = init.method ?? "GET";
  if (url.pathname === "/api/intake/store" && method === "GET")
    return Response.json({ store_id: session.store_id });
  const [operation, args] = route(
    url,
    method,
    typeof init.body === "string" ? JSON.parse(init.body) : undefined,
  );
  const response = await fetch("/api/tester/commands", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    signal: init.signal,
    headers: {
      "Content-Type": "application/json",
      "X-Tester-CSRF": session.csrf_token,
    },
    body: JSON.stringify({
      operation,
      arguments: args,
      expected_scope: session.scope_id,
    }),
  });
  if (!response.ok) {
    const value = await response.json();
    const errors: Record<number, string> = {
      401: "Your session is unavailable. Restore access and retry the original request.",
      403: "Access to this operation is unavailable. Keep the original request for recovery.",
      409: "This request conflicts with current workspace state. Keep its original identity and check the displayed source.",
      503: "Workspace access or the command result is unavailable. Keep and retry only the original request.",
    };
    return Response.json(
      {
        ...value,
        error:
          value.intake_not_saved === true ||
          value.context_not_saved === true ||
          value.email_not_saved === true
            ? "This request was not saved. Reload the exact source and review it before trying again."
            : (errors[response.status] ??
              "This request could not be confirmed. Keep its original recovery data."),
      },
      { status: response.status },
    );
  }
  if (operation !== "emails.download") return response;
  const value = await response.json();
  const bytes = new TextEncoder().encode(value.content);
  const hash = Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
  )
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  if (
    value.store_id !== session.store_id ||
    value.subject_id !== args.subject_id ||
    value.content_type !== "application/json" ||
    typeof value.content !== "string" ||
    hash !== value.content_sha256
  )
    throw new Error(
      "The download did not match the displayed subject. Reload its original export.",
    );
  return new Response(bytes, {
    headers: { "Content-Type": "application/json" },
  });
}
