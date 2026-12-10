import { workspaceFetch } from "./workspace-transport";
import {
  openRouterHeaders,
  openRouterSession,
  openRouterSessionId,
} from "./openrouter-session";
import type {
  OpenRouterCallback,
  OpenRouterSession,
} from "./openrouter-session";
import { monitoringCommand } from "./monitoring-session";

export type ValidationReport = {
  id: string;
  subject_id: string;
  draft_id: string;
  snapshot_id: string;
  evaluated_at: number;
  review_ready: boolean;
  authority: "none";
  checks: {
    id: string;
    label: string;
    required: boolean;
    status: "passed" | "failed" | "unknown" | "not_evaluated";
    detail: string;
  }[];
};
export type Act = (
  action: string,
  payload?: Record<string, unknown>,
) => Promise<boolean>;
export type Creative = {
  id: string;
  segment: string;
  arm: string;
  headline?: string;
  opening: string;
  locked_block?: string;
  hypothesis?: string;
  status: string;
  model?: string;
  evidence_ids?: string[];
  fact_id?: string;
  claim_check?: string;
};
export type Subject = {
  id: string;
  revision: number;
  draft_id: string;
  snapshot_id: string;
  evidence_epoch: number;
  audience_epoch: number;
};
export type Event = {
  sequence: number;
  kind: string;
  at: number;
  payload: Record<string, unknown> & { delivery?: DeliverySummary | null };
};
export type DeliverySummary = {
  status: "accepted" | "partially_accepted" | "rejected";
  intended_recipients: number;
  accepted_recipients: number;
  rejected_recipients: number;
  control_count: number;
};
export type Review = {
  case_id: string;
  subject: Subject;
  candidate_valid: boolean;
  validation_report: ValidationReport;
  approval_valid: boolean;
  blocked_reasons: string[];
  delivery?: DeliverySummary | null;
  approval: null | {
    id: string;
    decision: string;
    reason: string;
    actor: string;
    at: number;
    expires_at: number;
  };
  handoff: null | {
    id: string;
    recipients: number;
    accepted_at: number;
    subject_id: string;
    approval_id: string;
    draft_id: string;
    destination: string;
    mode: string;
  };
  manifest: {
    brief: { budget_pence: number };
    counts: Record<string, number>;
    variable_cost_pence: number;
    exclusion_reasons: Record<string, number>;
    creatives: Creative[];
    arm_counts: Record<string, number>;
  };
  authority: {
    pack: {
      product: string;
      checked_on: string;
      review_by: string;
      facts: { id: string; copy: string; qualification: string }[];
      sources: { title: string; url: string }[];
    };
    policy: Record<string, unknown>;
  };
  changes: null | {
    removed_count: number;
    added_count: number;
    copy_changed: boolean;
    cost_delta_pence: number;
  };
  events: Event[];
  revisions: Subject[];
};

export function partialDelivery(
  source: Pick<Review, "delivery"> | null | undefined,
) {
  const delivery = source?.delivery;
  return delivery?.status === "partially_accepted" ? delivery : null;
}

export type Recommendation = {
  segment: string;
  action: string;
  candidate_arm?: string;
  probability_beats_control?: number;
  probability_beats_other?: number;
  lift_mean?: number;
  lift_interval_90?: number[];
  response_intervals_90?: Record<string, number[]>;
  reason: string;
};
export type Learning = {
  cohort: { id: string; window_start: number; window_end: number };
  monitoring?: {
    revision: number;
    interval_seconds: number;
    status: "scheduled" | "paused" | "blocked" | "complete";
    position: number;
    report_count: number;
    next_due: number | null;
    last_checked: number | null;
    last_report_id: string | null;
    watermark: number | null;
    detail: string | null;
  } | null;
  status: string;
  enrolled: number;
  received: number;
  missing: number;
  beliefs: {
    segment: string;
    arm: string;
    trials: number;
    successes: number;
    alpha: number;
    beta: number;
    mean: number;
    creative_id: string;
  }[];
  recommendations: Recommendation[];
  events: Event[];
  limitations: string[];
};
export type Row = {
  id: string;
  segment: string;
  country: string;
  entity_type: string;
  suppressed: boolean;
  arm: string;
  score: number | null;
  address: string;
};
export type Session = {
  id: string;
  name: string;
  mode: "fixture" | "model";
  clock: number;
  clock_mode: "REAL" | "SIMULATED";
  parent_id?: string | null;
  created_at: number;
  case_id: string | null;
  run_id: string | null;
  cohort_id: string | null;
};
export type CopyRevision = {
  id: string;
  request_id: string;
  run_id: string | null;
  status: string;
  base_subject_id: string;
  target_id: string;
  feedback: string;
  published_subject_id: string | null;
  block: null | { code: string; detail: string };
  generation: null | {
    provider_error: string | null;
    outcome_uncertain: boolean;
    unresolved_calls: { key: string; status: string }[];
    failed_tasks: { capability: string; error_code: string }[];
  };
};
export type FollowupHypothesis = {
  schema: "followup-hypothesis/v1";
  segment: string;
  evidence_status: "strong" | "weak" | "absent";
  hypothesis: string;
  evidence_id: string;
  candidate: null | { arm: string; creative_id: string; hook?: string };
  limitations: string;
  evidence: {
    source_cohort: string;
    source_draft: string;
    groups: {
      arm: string;
      creative_id: string;
      trials: number;
      successes: number;
    }[];
    comparison: Recommendation | null;
  };
};
export type Followup = {
  id: string;
  source_cohort: string;
  eligible: boolean;
  source_label: string;
  hypothesis: string;
  hypotheses?: FollowupHypothesis[];
  brief: { budget_pence: number; segments: string[] };
  counts: Record<string, number>;
  cost_pence: number;
  snapshot_id: string;
  contexts: Record<string, string>;
  memory: unknown;
  learning: unknown;
  session_id: string | null;
  mode?: string;
  case_id?: string | null;
  generation?: {
    status: string;
    outcome_uncertain: boolean;
    provider_error: string | null;
  };
};
export type State = {
  followups?: Followup[];
  copy_revisions?: CopyRevision[];
  command_replayed?: boolean;
  session: Session;
  review: Review | null;
  audience: Row[];
  learning: Learning | null;
  tasks: unknown;
};
export const token = () =>
  document.querySelector<HTMLMetaElement>('meta[name="workspace-token"]')
    ?.content ?? "";

function modelCommand(path: string, payload: Record<string, unknown>) {
  const conversation =
    /^\/api\/conversations\/[^/]+\/(actions|confirm-copy-action|plan|preparations)$/.test(
      path,
    );
  const campaign = /^\/api\/sessions\/[^/]+\/copy-revisions$/.test(path);
  return (conversation && payload.fixture !== true) || campaign;
}

export class OpenRouterDisconnected extends Error {}

async function providerRequest<T>(
  action:
    | "begin"
    | "complete"
    | "status"
    | "advance"
    | "disconnect"
    | "disconnect-oauth",
  headers: Record<string, string>,
  signal?: AbortSignal,
  data: Record<string, string> = {},
) {
  const status = action === "status";
  const response = await workspaceFetch(`/api/openrouter/${action}`, {
    method: status ? "GET" : "POST",
    headers: {
      ...(!status ? { "Content-Type": "application/json" } : {}),
      "X-Workspace-Token": token(),
      ...headers,
    },
    body: status ? undefined : JSON.stringify(data),
    signal,
  });
  const result = await response.json();
  if (!response.ok) {
    if (result.openrouter_disconnected)
      throw new OpenRouterDisconnected(result.error);
    throw new Error(result.error ?? "OpenRouter is unavailable.");
  }
  return result as T;
}

export async function beginOpenRouter() {
  const result = await providerRequest<{ authorization_url: string }>("begin", {
    "X-OpenRouter-Session": openRouterSessionId(),
  });
  const url = new URL(result.authorization_url);
  if (url.origin !== "https://openrouter.ai" || url.pathname !== "/auth")
    throw new Error("OpenRouter authorization is unavailable.");
  return url.href;
}

export async function openRouterConnection(callback?: OpenRouterCallback) {
  const session = openRouterSessionId();
  const headers = { "X-OpenRouter-Session": session };
  const result = await providerRequest<{
    connection: OpenRouterSession | null;
    operator_model: string | null;
    operator_offer: OperatorModel | null;
  }>(callback ? "complete" : "status", headers, undefined, callback);
  currentOperatorOffer = result.operator_offer ?? null;
  return {
    session: result.connection ? { ...result.connection, session } : null,
    operatorModel: result.operator_offer,
  };
}

export function openRouterRequest(
  action: "advance" | "disconnect",
  session: OpenRouterSession,
  signal?: AbortSignal,
) {
  return providerRequest<{ ok: true }>(
    action === "disconnect" && session.source === "oauth"
      ? "disconnect-oauth"
      : action,
    openRouterHeaders({ ...session, model: undefined }),
    signal,
  );
}

export async function read<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await workspaceFetch(path, {
    headers: { "X-Workspace-Token": token() },
    signal,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? "Unable to load workspace");
  return result;
}
const pendingPrefix = "workspace-pending:";

function pendingKey(path: string, payload: Record<string, unknown>) {
  // Workspace commands have flat JSON fields. Match the server's order-independent identity.
  return (
    pendingPrefix +
    JSON.stringify([
      path,
      Object.fromEntries(
        Object.entries(payload).sort(([a], [b]) => a.localeCompare(b)),
      ),
    ])
  );
}

function migratePendingCommand() {
  const legacy = sessionStorage.getItem("workspace-pending");
  if (!legacy) return;
  let record: { signature: string; request_id: string };
  let path: string, payload: Record<string, unknown>;
  try {
    record = JSON.parse(legacy);
    [path, payload] = JSON.parse(record.signature);
    if (
      typeof path !== "string" ||
      !payload ||
      typeof payload !== "object" ||
      Array.isArray(payload) ||
      typeof record.request_id !== "string" ||
      !record.request_id
    )
      return;
  } catch {
    return;
  }
  const key = pendingKey(path, payload);
  if (!sessionStorage.getItem(key))
    // The single-record format predates browser-funded commands.
    sessionStorage.setItem(
      key,
      JSON.stringify({ requestId: record.request_id, browser: null }),
    );
  sessionStorage.removeItem("workspace-pending");
}

export class MessageNotSavedError extends Error {}
export class FollowupReceiptPendingError extends Error {}
export class AudienceNotSavedError extends Error {}
export class ModelSelectionNotSavedError extends Error {}

export type ModelFunding = {
  browser: Pick<OpenRouterSession, "binding" | "model"> | null;
  operator?: OperatorModel;
};

export type OperatorModel = {
  model: string;
  max_prompt_usd_per_million: number;
  max_completion_usd_per_million: number;
};

let currentOperatorOffer: OperatorModel | null = null;

function validOperatorModel(value: OperatorModel) {
  return (
    !!value &&
    Object.keys(value).sort().join() ===
      "max_completion_usd_per_million,max_prompt_usd_per_million,model" &&
    typeof value.model === "string" &&
    value.model.length > 0 &&
    value.model.length <= 160 &&
    !/\s/.test(value.model) &&
    [
      value.max_prompt_usd_per_million,
      value.max_completion_usd_per_million,
    ].every(
      (rate) => typeof rate === "number" && Number.isFinite(rate) && rate >= 0,
    )
  );
}

export const modelPriceTiers = {
  Free: [0, 0],
  "Lower cost": [0.25, 0.5],
  Standard: [1, 2],
  Terra: [1, 5],
} as const;

export function validModelFunding(value: ModelFunding): boolean {
  if (
    !value ||
    !["browser", "browser,operator"].includes(Object.keys(value).sort().join())
  )
    return false;
  if (Object.hasOwn(value, "operator"))
    return value.browser === null && validOperatorModel(value.operator!);
  if (value.browser === null) return true;
  const browser = value.browser;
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
    Object.hasOwn(modelPriceTiers, model.tier)
  );
}

export type SavedModelFunding = {
  model: string;
  browser_binding?: string;
  max_prompt_usd_per_million?: number;
  max_completion_usd_per_million?: number;
};

export function savedModelFunding(config: SavedModelFunding): ModelFunding {
  if (
    typeof config?.model !== "string" ||
    !config.model ||
    config.model.length > 160 ||
    /\s/.test(config.model)
  )
    throw new Error("The original model is unavailable.");
  if (config.browser_binding === undefined) {
    const operator = {
      model: config.model,
      max_prompt_usd_per_million: config.model.endsWith(":free")
        ? 0
        : config.max_prompt_usd_per_million!,
      max_completion_usd_per_million: config.model.endsWith(":free")
        ? 0
        : config.max_completion_usd_per_million!,
    };
    if (!validOperatorModel(operator))
      throw new Error("The original operator model rates are unavailable.");
    return { browser: null, operator };
  }
  const tier = (
    Object.keys(modelPriceTiers) as (keyof typeof modelPriceTiers)[]
  ).find(
    (tier) =>
      modelPriceTiers[tier][0] === config.max_prompt_usd_per_million &&
      modelPriceTiers[tier][1] === config.max_completion_usd_per_million,
  );
  if (!tier) throw new Error("The original model rate limits are unavailable.");
  const funding = {
    browser: {
      binding: config.browser_binding,
      model: { id: config.model, name: config.model, tier },
    },
  };
  if (!validModelFunding(funding))
    throw new Error("The original model funding is unavailable.");
  return funding;
}

export function modelOffer(operatorModel: OperatorModel | null) {
  const funding = captureModelFunding();
  if (!funding.browser && operatorModel) funding.operator = operatorModel;
  if (!validModelFunding(funding)) return null;
  const model = funding.browser?.model;
  const name = model?.name ?? operatorModel?.model;
  if (!name) return null;
  const payer = model ? "Your OpenRouter account" : "Workspace operator";
  const [input, output] = model
    ? modelPriceTiers[model.id.endsWith(":free") ? "Free" : model.tier]
    : [
        operatorModel!.max_prompt_usd_per_million,
        operatorModel!.max_completion_usd_per_million,
      ];
  return { funding, name, payer, input, output };
}

export function operatorFundingHeaders(
  funding: ModelFunding,
): Record<string, string> {
  if (!funding.operator)
    throw new Error(
      "This original request has no saved operator model offer. Inspect its saved progress before confirming new work.",
    );
  return { "X-Operator-Model-Offer": JSON.stringify(funding.operator) };
}

export function sameModelFunding(left: ModelFunding, right: ModelFunding) {
  return (
    left.browser?.binding === right.browser?.binding &&
    left.browser?.model?.id === right.browser?.model?.id &&
    left.browser?.model?.tier === right.browser?.model?.tier &&
    (!left.operator ||
      (left.operator.model === right.operator?.model &&
        left.operator.max_prompt_usd_per_million ===
          right.operator?.max_prompt_usd_per_million &&
        left.operator.max_completion_usd_per_million ===
          right.operator?.max_completion_usd_per_million))
  );
}

export function captureModelFunding(
  operator: OperatorModel | null = currentOperatorOffer,
): ModelFunding {
  const current = openRouterSession();
  return {
    browser: current
      ? { binding: current.binding, model: current.model }
      : null,
    ...(!current && operator ? { operator: { ...operator } } : {}),
  };
}

type PendingCommand = ModelFunding & {
  requestId: string;
  legacyFollowup?: true;
};

export function pendingPreparation(conversationId: string, revision: number) {
  const path = `/api/conversations/${conversationId}/preparations`;
  const prefix = pendingPrefix + "[" + JSON.stringify(path) + ",";
  const matches = Object.keys(sessionStorage)
    .filter((key) => key.startsWith(prefix))
    .map((key) => {
      const [, payload] = JSON.parse(key.slice(pendingPrefix.length));
      if (payload.expected_revision !== revision) return null;
      const { fixture, allow_model_copy, use_audience_catalogue } = payload;
      const record = sessionStorage.getItem(key);
      const inputs = {
        expected_revision: revision,
        fixture,
        allow_model_copy,
        ...(use_audience_catalogue === true
          ? { use_audience_catalogue: true }
          : {}),
      };
      if (
        typeof fixture !== "boolean" ||
        typeof allow_model_copy !== "boolean" ||
        key !== pendingKey(path, inputs) ||
        !record
      )
        throw new Error(
          "The original preparation inputs could not be verified.",
        );
      const stored = record.startsWith("{")
        ? (JSON.parse(record) as PendingCommand)
        : null;
      const funding = stored
        ? {
            browser: stored.browser,
            ...(stored.operator ? { operator: stored.operator } : {}),
          }
        : undefined;
      if (
        funding &&
        funding.browser !== null &&
        typeof funding.browser?.binding !== "string"
      )
        throw new Error(
          "The original preparation funding could not be verified.",
        );
      return { conversationId, ...inputs, funding };
    })
    .filter((intent) => intent !== null);
  if (matches.length > 1)
    throw new Error(
      "More than one preparation is pending for this brief. Inspect the saved conversation before retrying.",
    );
  return matches[0];
}

export type PreparationInputs = {
  expected_revision: number;
  fixture: boolean;
  allow_model_copy: boolean;
  use_audience_catalogue?: boolean;
};

export async function reconcilePreparation<
  T extends { id: string; revision: number },
>(conversationId: string, inputs: PreparationInputs, funding?: ModelFunding) {
  if (
    funding &&
    (!validModelFunding(funding) || (!funding.browser && !funding.operator))
  )
    throw new Error(
      "Confirm a current model and funding before preparing this saved brief.",
    );
  const path = `/api/conversations/${conversationId}/preparations`;
  const key = pendingKey(path, inputs);
  const before = sessionStorage.getItem(key);
  const remembered = pendingPreparation(
    conversationId,
    inputs.expected_revision,
  );
  if (
    remembered &&
    (remembered.fixture !== inputs.fixture ||
      remembered.allow_model_copy !== inputs.allow_model_copy ||
      !!remembered.use_audience_catalogue !== !!inputs.use_audience_catalogue)
  )
    throw new Error(
      "The original preparation permissions changed. Keep its recovery data.",
    );
  const { store_id } = await read<{ store_id: string }>("/api/intake/store");
  const response = await workspaceFetch(path + "/reconcile", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Token": token(),
      "X-Intake-Store": store_id,
    },
    body: JSON.stringify(inputs),
  });
  const result = (await response.json()) as {
    store_id: string;
    conversation_id: string;
    revision: number;
    fixture: boolean;
    allow_model_copy: boolean;
    use_audience_catalogue: boolean;
    preparation_not_admitted: boolean;
    conversation: T | null;
    error?: string;
  };
  if (!response.ok)
    throw new Error(
      result.error ??
        "Preparation reconciliation is unavailable. Keep its recovery data.",
    );
  if (
    result.store_id !== store_id ||
    result.conversation_id !== conversationId ||
    result.revision !== inputs.expected_revision ||
    result.fixture !== inputs.fixture ||
    result.allow_model_copy !== inputs.allow_model_copy ||
    result.use_audience_catalogue !== !!inputs.use_audience_catalogue ||
    typeof result.preparation_not_admitted !== "boolean"
  )
    throw new Error(
      "The original preparation could not be verified. Keep its recovery data.",
    );
  if (!result.preparation_not_admitted) {
    if (
      result.conversation?.id !== conversationId ||
      result.conversation.revision !== inputs.expected_revision
    )
      throw new Error(
        "The admitted preparation could not be verified. Keep its recovery data.",
      );
  } else {
    if (result.conversation !== null)
      throw new Error(
        "Preparation admission is unconfirmed. Keep its recovery data.",
      );
    if (funding) {
      if (sessionStorage.getItem(key) !== before)
        throw new Error(
          "The original preparation changed during recovery. Reload before continuing.",
        );
      if (before) {
        const old = before.startsWith("{")
          ? JSON.parse(before)
          : { requestId: before, browser: null };
        if (
          typeof old.requestId !== "string" ||
          !old.requestId ||
          old.browser !== null ||
          Object.hasOwn(old, "operator")
        )
          throw new Error(
            "The original preparation already has saved funding. Keep its recovery data.",
          );
        // Only explicit reconfirmation after native absence may fund this original key.
        sessionStorage.setItem(
          key,
          JSON.stringify({ requestId: old.requestId, ...funding }),
        );
      }
    }
  }
  return result;
}

async function observePendingFollowup<T>(
  conversationPath: string,
  payload: Record<string, unknown>,
  requestId: string,
): Promise<T | null> {
  const view = await read<{
    id: string;
    revision: number;
    actions: {
      id: string;
      request_id: string;
      revision: number;
      content: string;
      allow_model_copy: boolean;
    }[];
  }>(conversationPath);
  if (
    conversationPath !== `/api/conversations/${view.id}` ||
    !Array.isArray(view.actions)
  )
    throw new Error(
      "The workspace could not verify this follow-up. Retry checking its receipt.",
    );
  const action = view.actions.find((item) => item.request_id === requestId);
  if (!action) {
    // The server reads the revision before listing actions. Admission checks
    // that revision in the same transaction that saves the follow-up.
    if (
      typeof payload.expected_revision === "number" &&
      view.revision > payload.expected_revision
    )
      return null;
    throw new FollowupReceiptPendingError(
      "There is no saved receipt yet. Check again or resend the original follow-up.",
    );
  }
  if (
    action.revision !== payload.expected_revision ||
    action.content !== payload.content ||
    action.allow_model_copy !== payload.allow_model_copy
  )
    throw new Error("The saved follow-up differs from this pending message.");
  return {
    ...view,
    action_receipt: { id: action.id, revision: action.revision },
  } as T;
}

export async function command<T = State>(
  path: string,
  payload: Record<string, unknown>,
  funding?: ModelFunding | null,
  legacyFollowup?: {
    resend: boolean;
    acknowledge: () => void;
  },
): Promise<T> {
  if (/^\/api\/sessions\/[^/]+\/monitoring-(start|update)$/.test(path))
    return monitoringCommand<T>(path, payload, token());
  if (path.startsWith("/api/youtube/") || path.endsWith("/youtube-messages"))
    throw new Error("Advertising is unsupported. Retained work is read-only.");
  migratePendingCommand();
  const key = pendingKey(path, payload);
  const saved = sessionStorage.getItem(key);
  const usesModel = modelCommand(path, payload);
  const current = usesModel ? openRouterSession() : null;
  const followup = /^(\/api\/conversations\/[^/]+)\/actions$/.exec(path);
  const savedCommand = saved?.startsWith("{")
    ? (JSON.parse(saved) as PendingCommand)
    : null;
  const legacyRequestId =
    followup && (!savedCommand || savedCommand.legacyFollowup)
      ? (savedCommand?.requestId ?? saved)
      : null;
  if (legacyRequestId && followup && !legacyFollowup?.resend) {
    const result = await observePendingFollowup<T>(
      followup[1],
      payload,
      legacyRequestId,
    );
    legacyFollowup?.acknowledge();
    sessionStorage.removeItem(key);
    if (result === null)
      throw new MessageNotSavedError(
        "The brief has changed. Review it before sending this follow-up again.",
      );
    return result;
  }
  if (legacyFollowup?.resend && !legacyRequestId)
    throw new Error(
      "The original follow-up request ID is unavailable. Check its receipt before continuing.",
    );
  let pending: PendingCommand;
  if (savedCommand) {
    pending = savedCommand;
  } else if (!saved || legacyRequestId) {
    if (usesModel && funding === null && !legacyRequestId)
      throw new MessageNotSavedError(
        "The previous submission did not record a request ID. Review the text and send it again when ready.",
      );
    pending = {
      requestId: legacyRequestId ?? crypto.randomUUID(),
      ...(usesModel ? (funding ?? captureModelFunding()) : { browser: null }),
      ...(legacyRequestId ? { legacyFollowup: true } : {}),
    };
    // Persist before dispatch. Storage failure leaves the action undispatched.
    sessionStorage.setItem(key, JSON.stringify(pending));
  } else {
    if (usesModel)
      throw new Error(
        "This older pending request has no saved provider choice. Inspect the conversation before starting a new request.",
      );
    pending = { requestId: saved, browser: null };
  }
  let headers: Record<string, string> = {};
  if (pending.browser) {
    if (!current || current.binding !== pending.browser.binding)
      throw new Error(
        "The original OpenRouter connection is unavailable. Check the saved request before starting new work.",
      );
    headers = openRouterHeaders({ ...current, model: pending.browser.model });
  } else if (usesModel && pending.operator) {
    headers = operatorFundingHeaders(pending);
  } else if (
    /^\/api\/(conversations\/[^/]+\/draft|sessions\/[^/]+\/prepare)$/.test(path)
  ) {
    // These operations use settings bound by the server to existing work.
    headers = openRouterHeaders(openRouterSession());
  }
  const response = await workspaceFetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Token": token(),
      ...headers,
    },
    body: JSON.stringify({ ...payload, request_id: pending.requestId }),
  });
  const result = await response.json();
  if (
    legacyRequestId &&
    !response.ok &&
    (result.action_not_saved === true ||
      result.model_selection_not_saved === true)
  ) {
    // This attempt was rejected. An earlier request with the same ID may still commit.
    sessionStorage.setItem(key, legacyRequestId);
    throw new Error(
      result.error ??
        "The resend was rejected. Check the original follow-up receipt.",
    );
  }
  if (!response.ok && result.model_selection_not_saved === true) {
    sessionStorage.removeItem(key);
    throw new ModelSelectionNotSavedError(
      result.error ?? "Check the current model in OpenRouter settings.",
    );
  }
  if (
    !response.ok &&
    response.status === 409 &&
    result.action_not_saved === true &&
    /^\/api\/conversations\/[^/]+\/actions$/.test(path)
  ) {
    sessionStorage.removeItem(key);
    throw new MessageNotSavedError(
      result.error ?? "The follow-up was not saved.",
    );
  }
  if (
    !response.ok &&
    [400, 404, 409].includes(response.status) &&
    result.message_not_saved === true &&
    /^\/api\/conversations\/[^/]+\/(messages|sequence-messages|artifact-comments|writing-preferences)$/.test(
      path,
    )
  ) {
    sessionStorage.removeItem(key);
    throw new MessageNotSavedError(
      result.error ?? "The message was not saved.",
    );
  }
  if (
    !response.ok &&
    response.status === 409 &&
    result.audience_not_saved === true &&
    /^\/api\/conversations\/[^/]+\/audience$/.test(path)
  ) {
    sessionStorage.removeItem(key);
    throw new AudienceNotSavedError(
      result.error ?? "The audience was not confirmed.",
    );
  }
  if (!response.ok)
    throw new Error(
      result.error ??
        "The action did not return a confirmed result. Refresh before retrying.",
    );
  if (legacyRequestId) legacyFollowup?.acknowledge();
  sessionStorage.removeItem(key);
  return result;
}

export async function replay<T>(
  path: string,
  payload: Record<string, unknown>,
  requestId: string,
): Promise<T> {
  const response = await workspaceFetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Token": token(),
      "X-Workspace-Plan-Replay": "1",
      // This path observes an existing plan. The server selects its frozen configuration.
      ...openRouterHeaders(
        modelCommand(path, payload) ? openRouterSession() : null,
      ),
    },
    body: JSON.stringify({ ...payload, request_id: requestId }),
  });
  const result = await response.json();
  if (!response.ok)
    throw new Error(result.error ?? "Unable to resume this request.");
  return result;
}
export async function download(id: string, kind: string, subjectId: string) {
  const response = await workspaceFetch(
    `/api/sessions/${id}/artifacts/${kind}?subject_id=${encodeURIComponent(subjectId)}`,
    {
      headers: { "X-Workspace-Token": token() },
    },
  );
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error ?? "Unable to download this artifact");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download =
    kind + (["manifest", "handoff"].includes(kind) ? ".json" : ".csv");
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const money = (p: number) =>
  new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" }).format(
    p / 100,
  );
export const date = (v: number) =>
  new Date(v * 1000).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
  }) + " UTC";
export const percent = (v: number) =>
  new Intl.NumberFormat("en-GB", {
    style: "percent",
    maximumFractionDigits: 1,
  }).format(v);
