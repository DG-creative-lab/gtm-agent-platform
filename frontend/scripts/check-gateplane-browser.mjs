// Called only by scripts/check_gateplane_consumer.py --browser.
// All credentials arrive over stdin and remain in this disposable process.
import { chromium, expect } from "@playwright/test";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";
const input = createInterface({ input: process.stdin });
const lines = input[Symbol.asyncIterator]();
const read = async () => JSON.parse((await lines.next()).value);
const config = await read();
const step = async (name) => {
  process.stdout.write(JSON.stringify({ step: name }) + "\n");
  return read();
};
const browser = await chromium.launch();
let context;
try {
  // The fixture generates a self-signed localhost certificate. This relaxation
  // belongs only to this disposable proof; production issuer verification stays pinned.
  let page;
  for (let attempt = 0; attempt < 8; attempt++) {
    await context?.close();
    context = await browser.newContext({ ignoreHTTPSErrors: true });
    page = await context.newPage();
    page.on("dialog", (dialog) => dialog.accept());
    await page.goto(config.origin);
    await page
      .getByRole("button", { name: "Sign in to workspace", exact: true })
      .click();
    await page.waitForURL((url) => url.origin === config.issuer);
    await page.locator("#username").fill(config.username);
    await page.locator("#password").fill(config.password);
    await page.locator("#kc-login").click();
    await page.waitForURL((url) => url.origin === config.origin);
    if (new URL(page.url()).pathname === "/") break;
    assert.equal(new URL(page.url()).pathname, "/callback");
    assert.ok(
      attempt < 7,
      "No supported real issuer session after eight independent logins",
    );
  }
  const save = page.getByRole("button", {
    name: "Save company draft",
    exact: true,
  });
  await expect(save).toBeEnabled();
  if (config.intake_only) {
    await expect(
      page.getByRole("heading", {
        name: "Company and brief workspace",
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Save reviewed preparation context" }),
    ).toHaveCount(0);
    const refused = await page.evaluate(async () => {
      const session = await (
        await fetch("/api/tester/session", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        })
      ).json();
      const statuses = [];
      for (const operation of [
        "contexts.preview",
        "emails.prepare",
        "emails.export",
        "outcomes.list",
      ]) {
        const response = await fetch("/api/tester/commands", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Tester-CSRF": session.csrf_token,
          },
          body: JSON.stringify({
            operation,
            arguments: {},
            expected_scope: session.scope_id,
          }),
        });
        statuses.push(response.status);
      }
      return statuses;
    });
    assert.deepEqual(refused, [403, 403, 403, 403]);
  }
  const cookie = (await context.cookies(config.origin)).find((item) =>
    item.name.endsWith("-session"),
  );
  assert.ok(cookie?.httpOnly && cookie.secure && cookie.sameSite === "Lax");
  assert.ok(
    !(await page.evaluate(() => document.cookie)).includes(cookie.name),
  );
  let original, replay, brief, originalRequest;
  let bearerSeen = false;
  page.on("request", (request) => {
    if (
      new URL(request.url()).origin === config.origin &&
      request.headers().authorization
    )
      bearerSeen = true;
  });
  const commandPath = "**/api/tester/commands";
  await page.route(commandPath, async (route) => {
    const body = route.request().postDataJSON();
    if (body.operation === "companies.save") {
      originalRequest = body;
      const response = await route.fetch();
      assert.equal(
        response.status(),
        200,
        "Initial native save must succeed before discarding its reply",
      );
      original = await response.json();
      await route.abort();
    } else await route.continue();
  });
  await page
    .getByLabel("Company name", { exact: true })
    .fill("Synthetic issuer proof company");
  await save.click();
  await expect(
    page.getByRole("button", { name: "Retry original save", exact: true }),
  ).toBeEnabled();
  const pending = await page.evaluate(() =>
    sessionStorage.getItem("tester:workspace-intake-save:v1"),
  );
  assert.ok(pending && JSON.parse(pending).scope_id);
  await page.unroute(commandPath);
  await page.route(commandPath, async (route) => {
    const body = route.request().postDataJSON();
    if (body.operation === "companies.save") {
      assert.deepEqual(
        body,
        originalRequest,
        "Recovery must preserve the original request and scope",
      );
      const response = await route.fetch();
      replay = await response.json();
      await route.fulfill({ response });
    } else if (body.operation === "briefs.save") {
      const response = await route.fetch();
      assert.equal(response.status(), 200);
      brief = await response.json();
      await route.fulfill({ response });
    } else await route.continue();
  });
  await page
    .getByRole("button", { name: "Retry original save", exact: true })
    .click();
  await expect(
    page.getByText("Company original save confirmed: version 1.", {
      exact: true,
    }),
  ).toBeVisible();
  assert.equal(replay.replayed, true);
  assert.deepEqual(replay.snapshot, original.snapshot);
  await page
    .getByLabel("Company for this brief", { exact: true })
    .selectOption(original.snapshot.id);
  await page
    .getByLabel("Campaign objective", { exact: true })
    .fill("Synthetic local issuer intake proof");
  await page
    .getByRole("button", { name: "Save campaign brief", exact: true })
    .click();
  await expect(
    page.getByText("Brief saved: version 1.", { exact: true }),
  ).toBeVisible();
  await page.unroute(commandPath);
  assert.equal(brief.snapshot.draft.company_id, original.snapshot.id);
  assert.equal(brief.snapshot.draft.company_revision, 1);
  await step("restart");
  await page.reload();
  await page
    .getByLabel("Saved company drafts", { exact: true })
    .selectOption(original.snapshot.id);
  await expect(page.getByLabel("Company name", { exact: true })).toHaveValue(
    original.snapshot.draft.company_name,
  );
  await page
    .getByLabel("Saved campaign briefs", { exact: true })
    .selectOption(brief.snapshot.id);
  await expect(
    page.getByLabel("Campaign objective", { exact: true }),
  ).toHaveValue(brief.snapshot.draft.objective);
  await step("revoke");
  await page
    .getByRole("button", { name: "Check workspace access", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "Workspace access is unavailable",
  );
  await expect(page.getByLabel("Company name", { exact: true })).toBeHidden();
  // Logout uses the current cookie/CSRF even after product membership revocation.
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByText(/Signed out on this device/)).toBeVisible();
  assert.equal(
    (await context.cookies(config.origin)).filter((item) =>
      item.name.endsWith("-session"),
    ).length,
    0,
  );
  assert.equal(bearerSeen, false);
  const storage = await page.evaluate(() =>
    JSON.stringify({ ...sessionStorage, ...localStorage }),
  );
  assert.ok(!storage.includes(cookie.value));
  assert.ok(
    !storage.includes("csrf_token") &&
      !storage.includes("access_token") &&
      !storage.includes("id_token"),
  );
  // Restore membership so denial below proves canceled pending login state,
  // independently of the earlier product membership-revocation assertion.
  await step("restore");
  const pendingTab = await context.newPage();
  await pendingTab.goto(config.origin);
  await pendingTab
    .getByRole("button", { name: "Sign in to workspace", exact: true })
    .click();
  await pendingTab.waitForURL((url) => url.origin === config.issuer);
  const pendingCookie = (await context.cookies(config.origin)).find((item) =>
    item.name.endsWith("-login"),
  );
  assert.ok(
    pendingCookie,
    "An unfinished real login must exist before sign-out",
  );
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect
    .poll(async () =>
      (await context.cookies(config.origin)).some(
        (item) => item.name === pendingCookie.name,
      ),
    )
    .toBe(false);
  // Restore captured opaque proof to distinguish server cancellation from
  // simply deleting the browser's cookie. No secret is emitted in the report.
  await context.addCookies([pendingCookie]);
  await pendingTab.locator("#username").fill(config.username);
  await pendingTab.locator("#password").fill(config.password);
  const rejectedCallback = pendingTab.waitForResponse(
    (response) =>
      new URL(response.url()).origin === config.origin &&
      new URL(response.url()).pathname === "/callback",
  );
  await pendingTab.locator("#kc-login").click();
  assert.equal(
    (await rejectedCallback).status(),
    401,
    "Canceled pending login must reject its eventual callback",
  );
  assert.equal(
    (await context.request.get(config.origin + "/session")).status(),
    401,
  );
  await pendingTab.close();
  process.stdout.write(
    JSON.stringify({
      step: "result",
      checks: {
        chromium_real_authorization_code_pkce: true,
        opaque_httponly_secure_cookie_only: true,
        no_browser_authorization_or_persisted_token: true,
        ...(config.intake_only ? { intake_only_profile_enforced: true } : {}),
        exact_original_save_recovered_after_lost_reply: true,
        company_and_brief_reopened_through_fresh_bff_and_native_instances: true,
        sql_membership_revocation_hides_native_workspace: true,
        logout_closes_cookie_after_product_access_revocation: true,
        no_session_logout_cancels_pending_login_even_with_restored_cookie: true,
      },
    }) + "\n",
  );
} finally {
  await context?.close();
  await browser.close();
  input.close();
  process.stdin.destroy();
}
