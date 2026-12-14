import { test, expect } from "@playwright/test";
import { spawn, execFileSync } from "node:child_process";
import { mkdtemp, readFile, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const project = fileURLToPath(new URL("../..", import.meta.url));
async function isolated(run) {
  const root = await mkdtemp(join(tmpdir(), "tester-workspace-130-"));
  let child, exited;
  async function start(port = 0) {
    child = spawn(
      "python3",
      ["tests/tester_browser_fixture.py", root, String(port)],
      {
        cwd: project,
        env: {
          ...process.env,
          PYTHONPATH: "src:tests:.",
          OPENROUTER_API_KEY: "offline-tests-must-not-use-live-credentials",
        },
        stdio: ["ignore", "pipe", "pipe"],
      },
    );
    exited = new Promise((resolve) => child.once("exit", resolve));
    return new Promise((resolve, reject) => {
      let output = "",
        errors = "";
      const timer = setTimeout(
        () =>
          reject(new Error("Offline tester fixture did not start: " + errors)),
        30000,
      );
      child.stderr.on("data", (data) => {
        errors += data;
      });
      child.stdout.on("data", (data) => {
        output += data;
        const match = output.match(/http:\/\/127\.0\.0\.1:\d+/);
        if (match) {
          clearTimeout(timer);
          resolve(match[0]);
        }
      });
      child.once("error", (error) => {
        clearTimeout(timer);
        reject(error);
      });
      child.once("exit", () => {
        clearTimeout(timer);
        reject(new Error(errors));
      });
    });
  }
  try {
    const url = await start();
    const ids = JSON.parse(await readFile(join(root, "seed.json"), "utf8"));
    const restart = async (binding = "a") => {
      child.kill("SIGTERM");
      await exited;
      await writeFile(join(root, "active-binding"), binding);
      expect(await start(Number(new URL(url).port))).toBe(url);
    };
    await run(url, root, ids, restart);
  } finally {
    child?.kill("SIGTERM");
    await exited;
    await rm(root, { recursive: true, force: true });
  }
}
function counts(root) {
  return JSON.parse(
    execFileSync(
      "python3",
      [
        "-c",
        `import sqlite3,json,sys
with sqlite3.connect(sys.argv[1]+'/application.sqlite') as db:
 print(json.dumps({t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('intake_requests','model_calls','runs','review_commands')}))`,
        root,
      ],
      { encoding: "utf8", cwd: project },
    ),
  );
}
async function cookie(context, url, label = "a") {
  await context.addCookies([
    {
      name: "offline_session",
      value: label,
      url,
      httpOnly: true,
      sameSite: "Lax",
    },
  ]);
}
async function selectBrief(page, ids) {
  await page
    .getByLabel("Saved company drafts", { exact: true })
    .selectOption(ids.company);
  await page
    .getByLabel("Saved campaign briefs", { exact: true })
    .selectOption(ids.brief);
  return page.getByRole("region", {
    name: "Email preparation, review and export",
    exact: true,
  });
}
for (const mobile of [false, true])
  test(`tester browser reuses source review and exact email export across a cold start on ${mobile ? "mobile" : "desktop"}`, async ({
    page,
    context,
  }, testInfo) => {
    await isolated(async (url, root, ids, restart) => {
      await page.setViewportSize(
        mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 },
      );
      await cookie(context, url);
      const frozen = [];
      await page.route("**/api/tester/commands", async (route) => {
        const command = route.request().postDataJSON();
        if (
          [
            "contexts.confirm",
            "emails.prepare",
            "emails.decision",
            "emails.export",
          ].includes(command.operation)
        ) {
          const key =
            command.operation === "contexts.confirm"
              ? "tester:workspace-preparation-review:v1"
              : "tester:workspace-intake-email:v1";
          const pending = await page.evaluate(
            (key) => JSON.parse(sessionStorage.getItem(key)),
            key,
          );
          expect(pending.scope_id).toBe(command.expected_scope);
          expect(pending.payload).toEqual(command.arguments.payload);
          frozen.push(command.operation);
        }
        await route.continue();
      });

      const unexpected = [];
      page.on("request", (request) => {
        if (new URL(request.url()).origin !== url)
          unexpected.push(request.url());
      });
      await page.goto(url);
      await expect(
        page.getByRole("heading", { name: "Company & brief", exact: true }),
      ).toBeVisible();
      expect(await page.locator('meta[name="workspace-token"]').count()).toBe(
        0,
      );
      await expect(
        page.getByRole("button", { name: "Connect OpenRouter" }),
      ).toHaveCount(0);
      let area = await selectBrief(page, ids);
      await page.getByLabel("Include claim 1", { exact: true }).check();
      await page
        .getByLabel("Include the saved call to action", { exact: true })
        .check();
      await page
        .getByLabel("Input review note (required)", { exact: true })
        .fill("Keep the exact Aster claim, qualification and official CTA.");
      await page
        .getByLabel(
          "I reviewed these exact selected inputs. This does not verify claims or approve a campaign.",
          { exact: true },
        )
        .check();
      await page
        .getByRole("button", {
          name: "Save reviewed preparation context",
          exact: true,
        })
        .click();
      await expect(
        area.getByRole("button", {
          name: "Prepare synthetic email batch",
          exact: true,
        }),
      ).toBeEnabled();
      await area
        .getByLabel("Email source review note (required)")
        .fill("Checked exact official source wording and qualification.");
      await area
        .getByLabel(
          "I checked the exact selected wording, qualifications, official sources and CTA. Prepare synthetic emails only.",
          { exact: true },
        )
        .check();
      await area
        .getByRole("button", {
          name: "Prepare synthetic email batch",
          exact: true,
        })
        .click();
      await expect(
        area.getByRole("heading", {
          name: "Exact synthetic email batch",
          exact: true,
        }),
      ).toBeVisible();
      const download = area.getByRole("button", {
        name: "Download reviewed synthetic emails",
        exact: true,
      });
      await expect(download).toBeDisabled();
      await area
        .getByLabel("Email approval reason (required)")
        .fill("Reviewed exact recipients, wording, qualification and opt-out.");
      await area
        .getByLabel(
          "I reviewed every exact recipient, subject, text, HTML, qualification and opt-out field. Approve this synthetic export only.",
          { exact: true },
        )
        .check();
      await area
        .getByRole("button", {
          name: "Approve exact email export",
          exact: true,
        })
        .click();
      await expect(
        area.getByRole("status").filter({
          hasText: "Approved for this exact synthetic export only.",
        }),
      ).toBeVisible();
      const downloaded = page.waitForEvent("download");
      await download.click();
      const content = JSON.parse(
        await readFile(await (await downloaded).path(), "utf8"),
      );
      expect(content.live_send_authority).toBe("none");
      expect(content.emails[0].email.text).toContain(
        "Aster offers a retail advice package.",
      );
      expect(frozen).toEqual([
        "contexts.confirm",
        "emails.prepare",
        "emails.decision",
        "emails.export",
      ]);
      const before = counts(root);
      expect(before.model_calls).toBe(0);
      expect(before.runs).toBe(0);
      await expect(
        page.getByText(
          "Generate framing with the connected model, at most two requests",
          { exact: true },
        ),
      ).toHaveCount(0);
      const storage = await page.evaluate(() =>
        JSON.stringify({ ...sessionStorage, ...localStorage }),
      );
      expect(storage).not.toMatch(/human-a|service-a|csrf-a|offline_session/);
      expect(unexpected).toEqual([]);
      await expect(page.locator("body")).toHaveJSProperty(
        "scrollWidth",
        await page.evaluate(() => innerWidth),
      );
      await page.screenshot({
        path: testInfo.outputPath(
          `tester-${mobile ? "mobile" : "desktop"}.png`,
        ),
        fullPage: true,
      });
      await restart();
      await page.reload();
      area = await selectBrief(page, ids);
      await expect(download).toBeEnabled();
      expect(counts(root)).toEqual(before);
      const reopened = page.waitForEvent("download");
      await download.click();
      expect(
        JSON.parse(await readFile(await (await reopened).path(), "utf8")),
      ).toEqual(content);
      // A second explicit download creates one new export audit command. It
      // does not recreate preparation or approval and emits identical bytes.
      const afterRestart = {
        ...before,
        review_commands: before.review_commands + 1,
      };
      expect(counts(root)).toEqual(afterRestart);
      const records = JSON.parse(
        await readFile(join(root, "offline-proof.json"), "utf8"),
      );
      records.a.revoked = true;
      await writeFile(
        join(root, "offline-proof.json"),
        JSON.stringify(records),
      );
      await download.click();
      await expect(area.getByRole("alert")).toBeVisible();
      expect(counts(root)).toEqual(afterRestart);
      await page.reload();
      await expect(page.getByRole("alert")).toContainText(
        "Workspace access is unavailable",
      );
      await expect(
        page.getByRole("button", { name: "Save company draft", exact: true }),
      ).toHaveCount(0);
    });
  });

test("tester pending save keeps its original account after a lost reply and different-organization cold start", async ({
  page,
  context,
}) => {
  await isolated(async (url, root, ids, restart) => {
    await cookie(context, url);
    await page.goto(url);
    await expect(
      page.getByRole("button", { name: "Save company draft", exact: true }),
    ).toBeEnabled();
    await page
      .getByLabel("Company name", { exact: true })
      .fill("New synthetic company");
    const before = counts(root);
    await page.route("**/api/tester/commands", async (route) => {
      if (route.request().postDataJSON().operation === "companies.save") {
        await route.fetch();
        await route.abort();
      } else await route.continue();
    });
    await page
      .getByRole("button", { name: "Save company draft", exact: true })
      .click();
    const retry = page.getByRole("button", {
      name: "Retry original save",
      exact: true,
    });
    await expect(retry).toBeEnabled();
    expect(counts(root).intake_requests).toBe(before.intake_requests + 1);
    const pending = await page.evaluate(() =>
      sessionStorage.getItem("tester:workspace-intake-save:v1"),
    );
    expect(JSON.parse(pending).scope_id).toBeTruthy();
    await page.unroute("**/api/tester/commands");
    await restart("b");
    await cookie(context, url, "b");
    await page.reload();
    await expect(page.getByRole("alert")).toContainText(
      "original workspace and account",
    );
    await expect(retry).toHaveCount(0);
    await expect(page.getByLabel("Company name", { exact: true })).toHaveValue(
      "",
    );
    await page
      .getByRole("button", { name: "Check local save recovery", exact: true })
      .click();
    expect(counts(root).intake_requests).toBe(before.intake_requests + 1);
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem("tester:workspace-intake-save:v1"),
      ),
    ).toBe(pending);
    await restart();
    await cookie(context, url);
    await page.reload();
    await retry.click();
    await expect(retry).toHaveCount(0);
    expect(counts(root).intake_requests).toBe(before.intake_requests + 1);
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem("tester:workspace-intake-save:v1"),
      ),
    ).toBeNull();
    await page
      .getByLabel("Company name", { exact: true })
      .fill("Unsubmitted account-bound wording");
    const proofPath = join(root, "offline-proof.json");
    const proof = JSON.parse(await readFile(proofPath, "utf8"));
    proof.a.revoked = true;
    await writeFile(proofPath, JSON.stringify(proof));
    await page
      .getByRole("button", { name: "Check workspace access", exact: true })
      .click();
    await expect(page.getByRole("alert")).toContainText(
      "Workspace access is unavailable",
    );
    await expect(page.getByLabel("Company name", { exact: true })).toBeHidden();
    proof.a.revoked = false;
    await writeFile(proofPath, JSON.stringify(proof));
    await page
      .getByRole("button", { name: "Check workspace access", exact: true })
      .click();
    await expect(page.getByLabel("Company name", { exact: true })).toHaveValue(
      "Unsubmitted account-bound wording",
    );
  });
});

test("tester retained generation stays unavailable beside a reviewable fixed batch", async ({
  page,
  context,
}) => {
  await isolated(async (url, root, ids) => {
    execFileSync(
      "python3",
      [
        "-c",
        `from pathlib import Path
import sys
from acquisition.bootstrap import build_intake
from acquisition.campaigns import GroundedPreparationRequest, IntakeEmailGenerationRequest
from acquisition.creative import SourceEvidenceReview
from acquisition.reasoning import ModelConfig
app=build_intake(Path(sys.argv[1])/'application.sqlite')
org='organization-a'; actor='00000000-0000-0000-0001-000000000004'
p=app.emails.preview(org,'seed-context')
e=SourceEvidenceReview(tuple(r['id'] for r in p['references']),p['checked_on'],1,'Exact authored source review.',True,True)
app.emails.prepare(org,actor,'fixed-original',GroundedPreparationRequest('seed-context',p['id'],e,True))
app.email_generation.store.admit(org,actor,'queued-original',IntakeEmailGenerationRequest('seed-context',p['id'],e,True),ModelConfig('offline/original',max_calls=2,force_tool_choice=True))`,
        root,
      ],
      { cwd: project, env: { ...process.env, PYTHONPATH: "src" } },
    );
    const before = counts(root);
    await cookie(context, url);
    await page.goto(url);
    const area = await selectBriefWithBatch(page, ids);
    await expect(
      area.getByRole("status").filter({ hasText: "queued-original" }),
    ).toContainText("Model continuation is unavailable here");
    await expect(area.getByRole("alert")).toHaveCount(0);
    await expect(
      area.getByRole("button", {
        name: "Approve exact email export",
        exact: true,
      }),
    ).toBeEnabled();
    await expect(
      area.getByRole("button", {
        name: "Reconcile original generation",
        exact: true,
      }),
    ).toHaveCount(0);
    expect(counts(root)).toEqual(before);
    expect(before.model_calls).toBe(0);
    expect(before.runs).toBe(1); // The retained, unexecuted generation admission.
  });
});
async function selectBriefWithBatch(page, ids) {
  const area = await selectBrief(page, ids);
  await expect(
    area.getByRole("heading", {
      name: "Exact synthetic email batch",
      exact: true,
    }),
  ).toBeVisible();
  return area;
}

test("tester stale source review clears only its proven non-commit and allows fresh confirmation", async ({
  page,
  context,
}) => {
  await isolated(async (url, root, ids) => {
    await cookie(context, url);
    await page.goto(url);
    await selectBrief(page, ids);
    let won = false;
    await page.route("**/api/tester/commands", async (route) => {
      const command = route.request().postDataJSON();
      if (command.operation === "contexts.confirm" && !won) {
        won = true;
        const winner = structuredClone(command);
        winner.arguments.payload.request_id = "competing-review";
        expect(
          (await route.fetch({ postData: JSON.stringify(winner) })).status(),
        ).toBe(200);
      }
      await route.continue();
    });
    async function confirm() {
      await page.getByLabel("Include claim 1", { exact: true }).check();
      await page
        .getByLabel("Include the saved call to action", { exact: true })
        .check();
      await page
        .getByLabel("Input review note (required)", { exact: true })
        .fill("Review exact current source after concurrent confirmation.");
      await page
        .getByLabel(
          "I reviewed these exact selected inputs. This does not verify claims or approve a campaign.",
          { exact: true },
        )
        .check();
      await page
        .getByRole("button", {
          name: "Save reviewed preparation context",
          exact: true,
        })
        .click();
    }
    await confirm();
    await expect(page.getByRole("alert")).toContainText("was not saved");
    await expect(
      page.getByRole("button", {
        name: "Retry original preparation review",
        exact: true,
      }),
    ).toHaveCount(0);
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem("tester:workspace-preparation-review:v1"),
      ),
    ).toBeNull();
    await page
      .getByRole("button", {
        name: "Reload preparation sources and history",
        exact: true,
      })
      .click();
    await expect(
      page.getByRole("region", {
        name: "Review preparation context",
        exact: true,
      }),
    ).toContainText("Context version 2");
    await expect(
      page.getByRole("button", {
        name: "Save reviewed preparation context",
        exact: true,
      }),
    ).toBeEnabled();
    await confirm();
    await expect(
      page
        .getByRole("status")
        .filter({ hasText: "Original preparation review confirmed" }),
    ).toBeVisible();
    expect(counts(root).model_calls).toBe(0);
  });
});

test("tester sign-in uses a same-origin POST without browser credentials", async ({
  page,
}) => {
  await isolated(async (url) => {
    await page.goto(url);
    await page.route("**/login", async (route) => {
      const request = route.request();
      expect(request.method()).toBe("POST");
      expect(request.headers().origin).toBe(url);
      expect(request.headers().authorization).toBeUndefined();
      expect(request.postData() || "").toBe("");
      expect(request.headers().accept).toBe("application/json");
      await route.fulfill({
        json: { authorization_url: "https://identity.example.test/sign-in" },
      });
    });
    await page.route("https://identity.example.test/sign-in", async (route) => {
      await route.fulfill({
        contentType: "text/html",
        body: "<h1>Authored identity handoff</h1>",
      });
    });
    await page
      .getByRole("button", { name: "Sign in to workspace", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Authored identity handoff" }),
    ).toBeVisible();
  });
});

test("uncertain sign-out retains original save and confirms local closure separately from provider failure", async ({
  page,
  context,
}) => {
  await isolated(async (url, root) => {
    await cookie(context, url);
    await page.goto(url);
    await expect(
      page.getByRole("button", { name: "Save company draft", exact: true }),
    ).toBeEnabled();
    await page
      .getByLabel("Company name", { exact: true })
      .fill("Synthetic logout recovery");
    await page.route("**/api/tester/commands", async (route) => {
      if (route.request().postDataJSON().operation === "companies.save") {
        await route.fetch();
        await route.abort();
      } else await route.continue();
    });
    await page
      .getByRole("button", { name: "Save company draft", exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: "Retry original save", exact: true }),
    ).toBeEnabled();
    const pending = await page.evaluate(() =>
      sessionStorage.getItem("tester:workspace-intake-save:v1"),
    );
    const savedCounts = counts(root);
    let attempts = 0;
    await page.route("**/logout", async (route) => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers()["x-csrf-token"]).toBe("csrf-a");
      attempts++;
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: "{}",
        headers:
          attempts === 1
            ? {}
            : {
                "X-Session-State": "closed",
                "Set-Cookie": "offline_session=; Max-Age=0; Path=/",
              },
      });
    });
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Sign-out could not be confirmed",
    );
    await expect(page.getByLabel("Company name", { exact: true })).toBeHidden();
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem("tester:workspace-intake-save:v1"),
      ),
    ).toBe(pending);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByText(/Signed out on this device/)).toBeVisible();
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem("tester:workspace-intake-save:v1"),
      ),
    ).toBe(pending);
    expect(counts(root)).toEqual(savedCounts);
  });
});

test("sign-out retry resolves replacement CSRF without changing the original workspace", async ({
  page,
  context,
}) => {
  await isolated(async (url, root) => {
    await cookie(context, url);
    await page.goto(url);
    await expect(
      page.getByRole("button", { name: "Save company draft", exact: true }),
    ).toBeEnabled();
    const before = counts(root);
    let attempts = 0,
      identityReads = 0;
    await page.route("**/session", async (route) => {
      identityReads++;
      await route.fulfill({ json: { csrf_token: "replacement-csrf" } });
    });
    await page.route("**/logout", async (route) => {
      attempts++;
      expect(route.request().headers()["x-csrf-token"]).toBe(
        attempts === 1 ? "csrf-a" : "replacement-csrf",
      );
      await route.fulfill({ status: attempts === 1 ? 403 : 204 });
    });
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("Your session changed");
    expect(identityReads).toBe(0);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByText(/Signed out on this device/)).toBeVisible();
    expect(identityReads).toBe(1);
    expect(attempts).toBe(2);
    expect(counts(root)).toEqual(before);
  });
});

test("sign-out with only a pending login requires confirmed BFF closure", async ({
  page,
  context,
}) => {
  await isolated(async (url, root) => {
    await context.addCookies([
      { name: "authored_pending_login", value: "pending", url, httpOnly: true },
    ]);
    await page.goto(url);
    await expect(page.getByRole("alert")).toContainText(
      "Workspace access is unavailable",
    );
    const before = counts(root);
    let pending = true,
      attempts = 0;
    await page.route("**/session", async (route) =>
      route.fulfill({ status: 401 }),
    );
    await page.route("**/logout", async (route) => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers().cookie).toContain(
        "authored_pending_login=pending",
      );
      expect(route.request().headers()["x-csrf-token"]).toBeUndefined();
      attempts++;
      if (attempts === 1) await route.fulfill({ status: 503 });
      else {
        pending = false;
        await route.fulfill({
          status: 204,
          headers: {
            "Set-Cookie": "authored_pending_login=; Max-Age=0; Path=/",
          },
        });
      }
    });
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Sign-out could not be confirmed",
    );
    expect(attempts).toBe(1);
    expect(pending).toBe(true);
    await expect(page.getByText(/Signed out on this device/)).toHaveCount(0);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByText(/Signed out on this device/)).toBeVisible();
    expect(attempts).toBe(2);
    expect(pending).toBe(false);
    expect(
      (await context.cookies(url)).some(
        (c) => c.name === "authored_pending_login",
      ),
    ).toBe(false);
    expect(counts(root)).toEqual(before);
  });
});

for (const status of [503, 204]) {
  test(`access reply buffered before sign-out cannot resume the workspace after logout ${status}`, async ({
    page,
    context,
  }) => {
    // Hold an already parsed response body. Network cancellation alone cannot
    // prevent a callback which was buffered before sign-out from completing.
    await page.addInitScript(() => {
      const original = window.fetch.bind(window);
      window.fetch = async (...args) => {
        const response = await original(...args);
        if (
          new URL(String(args[0]), location.origin).pathname ===
          "/api/tester/session"
        ) {
          const json = response.json.bind(response);
          response.json = async () => {
            const value = await json();
            if (window.holdAccessReply) {
              window.holdAccessReply = false;
              window.accessReplyCaptured = true;
              await new Promise((resolve) => {
                window.releaseAccessReply = resolve;
              });
            }
            return value;
          };
        }
        return response;
      };
    });
    await isolated(async (url, root) => {
      await cookie(context, url);
      await page.goto(url);
      await expect(
        page.getByRole("button", { name: "Save company draft", exact: true }),
      ).toBeEnabled();
      const before = counts(root);
      await page.evaluate(() => {
        window.holdAccessReply = true;
      });
      await page
        .getByRole("button", { name: "Check workspace access", exact: true })
        .click();
      await expect
        .poll(() => page.evaluate(() => window.accessReplyCaptured))
        .toBe(true);
      await page.route("**/logout", async (route) =>
        route.fulfill({
          status,
          headers:
            status === 204
              ? { "Set-Cookie": "offline_session=; Max-Age=0; Path=/" }
              : {},
        }),
      );
      await page.getByRole("button", { name: "Sign out", exact: true }).click();
      if (status === 503)
        await expect(page.getByRole("alert")).toContainText(
          "Sign-out could not be confirmed",
        );
      else
        await expect(page.getByText(/Signed out on this device/)).toBeVisible();
      await page.evaluate(async () => {
        window.releaseAccessReply();
        await new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        );
      });
      if (status === 503)
        await expect(page.getByRole("alert")).toContainText(
          "Sign-out could not be confirmed",
        );
      else
        await expect(page.getByText(/Signed out on this device/)).toBeVisible();
      await expect(
        page.getByLabel("Company name", { exact: true }),
      ).toBeHidden();
      await expect(
        page.getByRole("button", {
          name: "Save company draft",
          exact: true,
          includeHidden: true,
        }),
      ).toHaveCount(status === 204 ? 0 : 1);
      if (status === 204) {
        let identityReads = 0;
        await page.route("**/session", async (route) => {
          identityReads++;
          await route.fulfill({ status: 401 });
        });
        await page.route("**/logout", async (route) => {
          expect(route.request().headers()["x-csrf-token"]).toBeUndefined();
          await route.fulfill({ status: 204 });
        });
        await page
          .getByRole("button", { name: "Sign out", exact: true })
          .click();
        await expect.poll(() => identityReads).toBe(1);
        await expect(page.getByText(/Signed out on this device/)).toBeVisible();
      }
      expect(counts(root)).toEqual(before);
    });
  });
}

test("intake-only workflow hides preparation and preserves edits across profile refusal", async ({
  page,
  context,
}) => {
  await isolated(async (url, root) => {
    let preparation = false;
    await page.route("**/api/tester/session", async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: { ...(await response.json()), preparation_enabled: preparation },
      });
    });
    await cookie(context, url);
    await page.goto(url);
    await expect(
      page.getByRole("heading", {
        name: "Company and brief workspace",
        exact: true,
      }),
    ).toBeVisible();
    await page
      .getByLabel("Company name", { exact: true })
      .fill("Keep these company edits");
    await expect(
      page.getByRole("button", { name: "Save reviewed preparation context" }),
    ).toHaveCount(0);
    const before = counts(root);
    preparation = true;
    await page.getByRole("button", { name: "Check workspace access" }).click();
    await expect(page.getByRole("alert")).toContainText(
      "available workspace workflow changed",
    );
    preparation = false;
    await page.getByRole("button", { name: "Check workspace access" }).click();
    await expect(page.getByLabel("Company name", { exact: true })).toHaveValue(
      "Keep these company edits",
    );
    expect(counts(root)).toEqual(before);
  });
});
