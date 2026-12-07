import { read, token, captureModelFunding } from "./api";
import type { ModelFunding } from "./api";
import { openRouterHeaders, openRouterSession } from "./openrouter-session";
import { intakeStore } from "./intake-api";
import type { Eligibility, GroundingCommand } from "./intake-preparation-api";

export type EmailEligibility = Eligibility & {
  original_email_request_id?: string;
  original_generation_request_id?: string;
};
export type EmailView = {
  request_id: string;
  store_id: string;
  subject: { id: string };
  review_ready: boolean;
  review_required: string[];
  approval_valid: boolean;
  approval: { id: string; decision: string; expires_at: number } | null;
  batch: {
    id: string;
    generation?: { model_config: { model: string } };
    request_id: string;
    targeting: string;
    cost_minor: number;
    binding: {
      store_id: string;
      context_request_id: string;
      context_fingerprint: string;
      request: Omit<GroundingCommand, "request_id">;
      expires_at: number;
    };
    content: {
      rows: {
        id: string;
        email: {
          to: string;
          from: string;
          from_name: string;
          reply_to: string;
          subject: string;
          text: string;
          html: string;
        };
      }[];
    };
  };
};
export type EmailOperation =
  "generate" | "prepare" | "decision" | "revoke" | "export";
export type GenerationCommand = Omit<
  GroundingCommand,
  "confirmed_synthetic_preparation"
> & { allow_model_generation: true };
export type EmailPayload =
  | GenerationCommand
  | GroundingCommand
  | {
      request_id: string;
      preparation_request_id: string;
      subject_id?: string;
      approval_id?: string;
      decision?: string;
      reason?: string;
      ttl_seconds?: number;
    };
export type PendingEmail = {
  store_id: string;
  context_request_id: string;
  context_fingerprint: string;
  operation: EmailOperation;
  payload: EmailPayload;
  funding?: ModelFunding;
};
export type EmailReceipt = {
  request_id: string;
  actor: string;
  kind: string;
  purpose: string;
  inputs: Record<string, unknown>;
  value: {
    subject_id?: string;
    approval_id?: string;
    id?: string;
    purpose: string;
  };
};
const key = "workspace-intake-email:v1";
const fields: Record<EmailOperation, string[]> = {
  generate: [
    "request_id",
    "context_request_id",
    "preview_id",
    "evidence",
    "allow_model_generation",
  ],
  prepare: [
    "request_id",
    "context_request_id",
    "preview_id",
    "evidence",
    "confirmed_synthetic_preparation",
  ],
  decision: [
    "request_id",
    "preparation_request_id",
    "subject_id",
    "decision",
    "reason",
    "ttl_seconds",
  ],
  revoke: ["request_id", "preparation_request_id", "approval_id", "reason"],
  export: ["request_id", "preparation_request_id", "subject_id", "approval_id"],
};
export type GenerationStatus = {
  request_id: string;
  store_id: string;
  context_fingerprint: string;
  request: Omit<GenerationCommand, "request_id">;
  model_config: {
    model: string;
    browser_binding?: string;
    max_prompt_usd_per_million: number;
    max_completion_usd_per_million: number;
  };
  status:
    | "queued"
    | "running"
    | "ready_to_publish"
    | "completed"
    | "failed"
    | "cancelled";
  calls: { status: string; error: string | null }[];
};
export class EmailFundingUnavailable extends Error {}
const tiers = {
  Free: [0, 0],
  "Lower cost": [0.25, 0.5],
  Standard: [1, 2],
} as const;
function validFunding(value: ModelFunding): boolean {
  if (!value || Object.keys(value).join() !== "browser") return false;
  const browser = value.browser;
  if (browser === null) return true;
  const model = browser?.model;
  return (
    !!browser &&
    Object.keys(browser).sort().join() === "binding,model" &&
    typeof browser.binding === "string" &&
    /^[a-f0-9]{64}$/.test(browser.binding) &&
    !!model &&
    Object.keys(model).sort().join() === "id,name,tier" &&
    typeof model.id === "string" &&
    model.id.length > 0 &&
    model.id.length <= 160 &&
    !/\s/.test(model.id) &&
    typeof model.name === "string" &&
    model.name.length > 0 &&
    model.name.length <= 512 &&
    Object.hasOwn(tiers, model.tier)
  );
}
function admittedFunding(status: GenerationStatus): ModelFunding {
  const config = status.model_config;
  if (
    !config ||
    typeof config.model !== "string" ||
    !config.model ||
    config.model.length > 160 ||
    /\s/.test(config.model)
  )
    throw new EmailFundingUnavailable(
      "The original generation model settings are unavailable. Keep its recovery data.",
    );
  if (config.browser_binding === undefined) return { browser: null };
  const tier = (Object.keys(tiers) as (keyof typeof tiers)[]).find(
    (t) =>
      tiers[t][0] === config.max_prompt_usd_per_million &&
      tiers[t][1] === config.max_completion_usd_per_million,
  );
  const funding: ModelFunding = {
    browser: {
      binding: config.browser_binding,
      model: { id: config.model, name: config.model, tier: tier! },
    },
  };
  if (!validFunding(funding))
    throw new EmailFundingUnavailable(
      "The original generation funding cannot be restored. Keep its request and inspect its saved model settings.",
    );
  return funding;
}
function generationHeaders(c: PendingEmail, status: GenerationStatus | null) {
  if (status?.status === "ready_to_publish") return {};
  // Older unadmitted commands have no recoverable funding authority. Never infer it from today's selector.
  const funding = c.funding ?? (status ? admittedFunding(status) : null);
  if (!funding || !validFunding(funding))
    throw new EmailFundingUnavailable(
      "This original generation has no saved funding selection. Keep its recovery data or stop the original request before starting again.",
    );
  if (status) {
    const native = admittedFunding(status);
    if (
      funding.browser?.binding !== native.browser?.binding ||
      funding.browser?.model?.id !== native.browser?.model?.id ||
      funding.browser?.model?.tier !== native.browser?.model?.tier
    )
      throw new EmailFundingUnavailable(
        "The saved funding does not match the original generation admission. Keep its recovery data.",
      );
  }
  if (!funding.browser) return {};
  const current = openRouterSession();
  if (!current || current.binding !== funding.browser.binding)
    throw new EmailFundingUnavailable(
      "Reconnect the original OpenRouter key in this tab before retrying this generation.",
    );
  return openRouterHeaders({ ...current, model: funding.browser.model });
}
function assertGenerationSource(c: PendingEmail, status: GenerationStatus) {
  const { request_id, ...request } = c.payload;
  if (
    status.request_id !== request_id ||
    status.store_id !== c.store_id ||
    status.context_fingerprint !== c.context_fingerprint ||
    stable(status.request) !== stable(request) ||
    ![
      "queued",
      "running",
      "ready_to_publish",
      "completed",
      "failed",
      "cancelled",
    ].includes(status.status)
  )
    throw new Error(
      "Original generation receipt did not match. Keep its recovery data.",
    );
}
export function generationStatus(request: string, signal?: AbortSignal) {
  return read<GenerationStatus>(
    `/api/intake/email-generations/${encodeURIComponent(request)}`,
    signal,
  );
}
function stable(value: unknown): string {
  if (Array.isArray(value)) return "[" + value.map(stable).join(",") + "]";
  if (value && typeof value === "object")
    return (
      "{" +
      Object.entries(value)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, v]) => JSON.stringify(k) + ":" + stable(v))
        .join(",") +
      "}"
    );
  return JSON.stringify(value);
}
export function pendingEmail(): PendingEmail | null {
  const raw = sessionStorage.getItem(key);
  if (raw === null) return null;
  try {
    const v = JSON.parse(raw),
      p = v.payload,
      op = v.operation as EmailOperation;
    if (
      ![
        "context_fingerprint,context_request_id,operation,payload,store_id",
        ...(op === "generate"
          ? [
              "context_fingerprint,context_request_id,funding,operation,payload,store_id",
            ]
          : []),
      ].includes(Object.keys(v).sort().join()) ||
      (Object.hasOwn(v, "funding") && !validFunding(v.funding)) ||
      !Object.hasOwn(fields, op) ||
      Object.keys(p).sort().join() !== [...fields[op]].sort().join() ||
      ![
        v.store_id,
        v.context_request_id,
        v.context_fingerprint,
        p.request_id,
      ].every((x) => typeof x === "string" && x.length > 0 && x.length <= 160)
    )
      throw new Error();
    if (op === "prepare" || op === "generate") {
      const e = p.evidence;
      if (
        (op === "prepare"
          ? p.confirmed_synthetic_preparation !== true
          : p.allow_model_generation !== true) ||
        p.context_request_id !== v.context_request_id ||
        typeof p.preview_id !== "string" ||
        !e ||
        Object.keys(e).sort().join() !==
          "checked_on,confirmed_exact_wording,confirmed_official_sources,note,reference_ids,review_days" ||
        !Array.isArray(e.reference_ids) ||
        !e.reference_ids.length ||
        e.reference_ids.length > 60 ||
        !e.reference_ids.every(
          (x: unknown) => typeof x === "string" && x.length <= 160,
        ) ||
        typeof e.checked_on !== "string" ||
        !/^\d{4}-\d{2}-\d{2}$/.test(e.checked_on) ||
        !Number.isInteger(e.review_days) ||
        e.review_days < 1 ||
        e.review_days > 30 ||
        typeof e.note !== "string" ||
        !e.note ||
        e.note.length > 1000 ||
        e.confirmed_official_sources !== true ||
        e.confirmed_exact_wording !== true
      )
        throw new Error();
    } else {
      if (
        typeof p.preparation_request_id !== "string" ||
        !p.preparation_request_id ||
        p.preparation_request_id.length > 160
      )
        throw new Error();
      for (const f of fields[op].filter(
        (f) =>
          !["request_id", "preparation_request_id", "ttl_seconds"].includes(f),
      ))
        if (typeof p[f] !== "string" || !p[f] || p[f].length > 1000)
          throw new Error();
      if (
        op === "decision" &&
        (!["approve", "reject"].includes(p.decision) ||
          !Number.isInteger(p.ttl_seconds) ||
          p.ttl_seconds < 1 ||
          p.ttl_seconds > 86400)
      )
        throw new Error();
    }
    return v;
  } catch {
    throw new Error(
      "The original email command could not be restored. Keep its recovery data and restore this browser session.",
    );
  }
}
export function queueEmail(command: PendingEmail) {
  if (pendingEmail())
    throw new Error("Reconcile the original email command first.");
  const queued =
    command.operation === "generate"
      ? { ...command, funding: command.funding ?? captureModelFunding() }
      : command;
  if (queued.operation === "generate" && !validFunding(queued.funding!))
    throw new EmailFundingUnavailable(
      "Choose an OpenRouter model and tier before queuing generation.",
    );
  sessionStorage.setItem(key, JSON.stringify(queued));
  const restored = pendingEmail();
  if (stable(restored) !== stable(queued))
    throw new Error("Email recovery could not be saved exactly.");
  return restored!;
}
export function emailEligibility(contextRequest: string, signal?: AbortSignal) {
  return read<EmailEligibility>(
    `/api/intake/emails/eligibility?context_request_id=${encodeURIComponent(contextRequest)}`,
    signal,
  );
}
export function emailView(request: string, signal?: AbortSignal) {
  return read<EmailView>(
    `/api/intake/emails/requests/${encodeURIComponent(request)}`,
    signal,
  );
}
export class EmailRejected extends Error {}
export async function dispatchEmail(
  c: PendingEmail,
): Promise<EmailView | EmailReceipt> {
  if (stable(pendingEmail()) !== stable(c))
    throw new Error(
      "The original email command changed in storage. Reload to recover it.",
    );
  if ((await intakeStore()) !== c.store_id)
    throw new Error(
      "Restore the original workspace store before retrying this email command.",
    );
  if (c.operation === "generate") {
    const path = `/api/intake/email-generations/${encodeURIComponent(c.payload.request_id)}`;
    let statusResponse = await fetch(path, {
      headers: { "X-Workspace-Token": token() },
    });
    let status = statusResponse.ok ? await statusResponse.json() : null;
    if (!statusResponse.ok && statusResponse.status !== 404)
      throw new Error(
        "Keep the original generation request and retry when its status is available.",
      );
    if (status) assertGenerationSource(c, status);
    if (
      !status ||
      !["completed", "failed", "cancelled"].includes(status.status)
    ) {
      statusResponse = await fetch(
        `/api/intake/email-generations${status ? "/resume" : ""}`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Workspace-Token": token(),
            "X-Intake-Store": c.store_id,
            ...generationHeaders(c, status),
          },
          body: JSON.stringify(
            status ? { request_id: c.payload.request_id } : c.payload,
          ),
        },
      );
      status = await statusResponse.json();
      if (!statusResponse.ok) {
        if (status.email_not_saved === true && status.store_id === c.store_id) {
          sessionStorage.removeItem(key);
          throw new EmailRejected(status.error);
        }
        throw new Error(
          status.error ?? "Keep the original generation request for recovery.",
        );
      }
    }
    assertGenerationSource(c, status);
    const { request_id, ...request } = c.payload;
    if (["failed", "cancelled"].includes(status.status)) {
      sessionStorage.removeItem(key);
      throw new EmailRejected(
        `Generation ${status.status}. It will not be repeated. Review the original call status before creating new source inputs.`,
      );
    }
    if (status.status !== "completed")
      throw new Error(
        "The original generation is still running. Reconcile it or stop it before continuing.",
      );
    const view = await emailView(request_id);
    if (
      view.request_id !== request_id ||
      view.batch.request_id !== request_id ||
      view.store_id !== c.store_id ||
      view.batch.binding.context_fingerprint !== c.context_fingerprint ||
      stable(view.batch.binding.request) !== stable(request)
    )
      throw new Error(
        "Generated email source did not match. Keep its recovery data.",
      );
    sessionStorage.removeItem(key);
    return view;
  }
  const op = c.operation === "revoke" ? "revocation" : c.operation;
  const path =
    c.operation === "prepare"
      ? `/api/intake/emails/requests/${encodeURIComponent(c.payload.request_id)}`
      : `/api/intake/emails/commands/${op}/${encodeURIComponent(c.payload.request_id)}`;
  let response = await fetch(path, {
    headers: { "X-Workspace-Token": token() },
  });
  if (!response.ok && response.status !== 404)
    throw new Error(
      "Original email command status is unavailable. Keep and retry the same command.",
    );
  if (response.status === 404)
    response = await fetch(`/api/intake/emails/${c.operation}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Workspace-Token": token(),
        "X-Intake-Store": c.store_id,
      },
      body: JSON.stringify(c.payload),
    });
  const value = await response.json();
  if (!response.ok) {
    if (value.email_not_saved === true && value.store_id === c.store_id) {
      sessionStorage.removeItem(key);
      throw new EmailRejected(value.error);
    }
    throw new Error(
      value.error ??
        "Email command is uncertain. Reconcile its original identity.",
    );
  }
  if (c.operation === "prepare") {
    const { request_id, ...request } = c.payload;
    if (
      value.request_id !== request_id ||
      value.store_id !== c.store_id ||
      value.batch?.binding?.store_id !== c.store_id ||
      value.batch?.binding?.context_fingerprint !== c.context_fingerprint ||
      stable(value.batch.binding.request) !== stable(request)
    )
      throw new Error(
        "The original email preparation receipt could not be verified. Keep its recovery data.",
      );
  } else {
    const { request_id, preparation_request_id, ...rest } =
      c.payload as Exclude<EmailPayload, GroundingCommand | GenerationCommand>;
    if (
      value.request_id !== request_id ||
      value.actor !==
        (c.operation === "export" ? "local-operator" : "local-reviewer") ||
      value.kind !== `intake_email_${op}` ||
      value.purpose !== "synthetic_intake_email_export/v1" ||
      stable(value.inputs) !==
        stable({ request_id: preparation_request_id, ...rest })
    )
      throw new Error(
        "The original email review receipt could not be verified. Keep its recovery data.",
      );
  }
  sessionStorage.removeItem(key);
  return value;
}
export async function downloadEmail(
  request: string,
  subject: string,
  storeId: string,
) {
  if ((await intakeStore()) !== storeId)
    throw new Error(
      "Restore the original workspace store before downloading this email package.",
    );
  const response = await fetch(
    `/api/intake/emails/exports/${encodeURIComponent(request)}?subject_id=${encodeURIComponent(subject)}`,
    { headers: { "X-Workspace-Token": token() } },
  );
  if (!response.ok) {
    const value = await response.json();
    throw new Error(
      value.error ?? "This exact email export is no longer authorized.",
    );
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "reviewed-synthetic-emails.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function recoverGeneration(
  request: string,
  storeId: string,
  context: string,
  fingerprint: string,
): Promise<PendingEmail> {
  const status = await generationStatus(request);
  if (
    status.request_id !== request ||
    status.store_id !== storeId ||
    status.context_fingerprint !== fingerprint ||
    status.request.context_request_id !== context
  )
    throw new Error("Restore the original generation store and source.");
  return queueEmail({
    store_id: storeId,
    context_request_id: context,
    context_fingerprint: fingerprint,
    operation: "generate",
    payload: { request_id: request, ...status.request },
    funding: admittedFunding(status),
  });
}
export async function stopGeneration(c: PendingEmail) {
  if ((await intakeStore()) !== c.store_id)
    throw new Error("Restore the original generation store before stopping.");
  const response = await fetch("/api/intake/email-generations/stop", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Token": token(),
      "X-Intake-Store": c.store_id,
    },
    body: JSON.stringify({ request_id: c.payload.request_id }),
  });
  if (!response.ok)
    throw new Error("Stop could not be confirmed. Keep the original request.");
  const status = await response.json();
  if (
    status.status === "cancelled_before_admission" &&
    status.store_id === c.store_id &&
    status.request_id === c.payload.request_id
  ) {
    sessionStorage.removeItem(key);
    throw new EmailRejected(
      "Generation stopped before admission. The original key cannot admit delayed work.",
    );
  }
  const { request_id, ...request } = c.payload;
  if (
    status.store_id !== c.store_id ||
    status.request_id !== request_id ||
    status.context_fingerprint !== c.context_fingerprint ||
    stable(status.request) !== stable(request)
  )
    throw new Error(
      "Stop receipt did not match the original generation. Keep its recovery data.",
    );
  if (status.status === "completed") return dispatchEmail(c);
  if (status.status !== "cancelled")
    throw new Error("Stop is unresolved. Keep the original request.");
  sessionStorage.removeItem(key);
  throw new EmailRejected(
    "Original generation stopped. Recorded call observations are retained. No further calls or proposal publication are allowed.",
  );
}
