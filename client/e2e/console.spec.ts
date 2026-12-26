import { expect, test, type Page } from "@playwright/test";

function env(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set. Run scripts/with-atlas.sh.`);
  return value;
}

/** What an agent does, straight against the API. */
async function agent<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${env("ATLAS_TEST_ENDPOINT")}/api/v1${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env("ATLAS_TEST_API_KEY")}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json() as Promise<T>;
}

let sequence = 0;

async function register(amount: number, extra: object = {}) {
  const key = `case:${Date.now()}-${process.pid}:${++sequence}`;
  const action = await agent<{ id: string; state: string }>("/actions", {
    name: "payments.refund",
    operation_key: key,
    agent: "refund-bot",
    resource: { type: "invoice", id: `INV-${sequence}` },
    input: { amount, customer: { country: "DE" }, card: "4242" },
    sensitive_fields: ["/card"],
    ...extra,
  });
  return { ...action, key };
}

const claim = (id: string) =>
  agent<{ attempt_id: string; fencing_token: number }>(`/actions/${id}/claims`, {
    claim_request_id: crypto.randomUUID(),
  });

async function signIn(page: Page, role: "OPERATOR" | "DEVELOPER") {
  await page.getByLabel("Email").fill(env(`ATLAS_TEST_${role}_EMAIL`));
  await page.getByLabel("Password").fill(env(`ATLAS_TEST_${role}_PASSWORD`));
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname !== "/sign-in");
}

test("an operator finds a request, approves it, and sees it run", async ({ page }) => {
  const action = await register(5000);
  await page.goto("/approvals");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fapprovals/);
  await signIn(page, "OPERATOR");
  await expect(page).toHaveURL(/\/approvals$/);

  await page.goto(`/actions?search=${encodeURIComponent(action.key)}`);
  await page.getByRole("link", { name: "payments.refund" }).click();
  await expect(page.getByText("Waiting for an operator")).toBeVisible();
  await page.getByRole("link", { name: "Review the request" }).click();

  await expect(page.getByRole("row", { name: "amount 5000" })).toBeVisible();
  await expect(page.getByRole("row", { name: "customer.country" })).toContainText("DE");
  await expect(page.getByRole("row", { name: "card Hidden" })).toBeVisible();
  await expect(page.getByText("You cannot see every value")).toBeVisible();
  await expect(page.getByText("Refunds above 20.00 need an operator.")).toBeVisible();

  await page.getByLabel("Reason").fill("Customer was charged twice.");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Approved" })).toBeVisible();

  const attempt = await claim(action.id);
  await agent(`/actions/${action.id}/attempts/${attempt.attempt_id}/outcomes`, {
    fencing_token: attempt.fencing_token,
    outcome: "applied",
    receipt: { provider_reference: "re_42" },
  });
  await page.goto(`/actions/${action.id}`);
  await expect(page.getByText("It happened, and it cannot run again.")).toBeVisible();
  const history = page.locator("section", { hasText: "History" }).getByRole("listitem");
  await expect(history).toHaveCount(5);
  await expect(history.nth(2)).toContainText(env("ATLAS_TEST_OPERATOR_EMAIL"));
  await expect(page.getByText("re_42").first()).toBeVisible();
});

test("a rejection needs a reason and is final", async ({ page }) => {
  const action = await register(6000);
  await page.goto(`/actions/${action.id}`);
  await signIn(page, "OPERATOR");
  await page.getByRole("link", { name: "Review the request" }).click();
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByRole("heading", { name: "Approve this action?" })).toBeVisible();
  await page.getByLabel("Reason").fill("   ");
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("Enter a reason")).toBeVisible();
  await page.getByLabel("Reason").fill("Not our invoice.");
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByRole("heading", { name: "Rejected" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
});

test("someone else deciding first is explained", async ({ page, context }) => {
  const action = await register(7000);
  await page.goto(`/actions/${action.id}`);
  await signIn(page, "OPERATOR");
  await page.getByRole("link", { name: "Review the request" }).click();
  await page.getByLabel("Reason").fill("Fine by me.");

  const other = await context.newPage();
  await other.goto(page.url());
  await other.getByLabel("Reason").fill("Duplicate request.");
  await other.getByRole("button", { name: "Reject" }).click();
  await expect(other.getByRole("heading", { name: "Rejected" })).toBeVisible();

  await page.getByRole("button", { name: "Approve" }).click();
  // Either the page had already refreshed, or the decision is refused with the reason.
  const refreshed = page.getByRole("heading", { name: "Rejected" });
  const refused = page.getByText("This request was decided");
  await expect(refreshed.or(refused).first()).toBeVisible();
});

test("an operator settles an unknown outcome with evidence", async ({ page }) => {
  const action = await register(100);
  const attempt = await claim(action.id);
  await agent(`/actions/${action.id}/attempts/${attempt.attempt_id}/outcomes`, {
    fencing_token: attempt.fencing_token,
    outcome: "unknown",
    reason: "The provider timed out.",
  });
  await page.goto("/");
  await signIn(page, "OPERATOR");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("unsettled");
  await page.getByRole("link", { name: "Exceptions" }).click();
  await page.locator(`a[href="/actions/${action.id}"]`).click();

  await expect(page.getByText("It may or may not have happened.")).toBeVisible();
  await expect(page.getByRole("button", { name: /retry|again/i })).toHaveCount(0);
  await page.getByRole("button", { name: "Look up now" }).click();
  await expect(page.getByText("Asked for a lookup")).toBeVisible();

  await page.getByLabel("It happened").check();
  await page.getByLabel("Evidence").fill("https://provider.example/re_7");
  await page.getByLabel("Reason").fill("The refund is in the provider's dashboard.");
  await page.getByRole("button", { name: "Record the outcome" }).click();
  // The browser insists on the confirmation.
  await expect(page.getByText("It happened, and it cannot run again.")).toHaveCount(0);
  await page.getByLabel("I checked this at the provider").check();
  await page.getByRole("button", { name: "Record the outcome" }).click();
  await expect(page.getByText("It happened, and it cannot run again.")).toBeVisible();
  await expect(page.getByText("Recorded by an operator")).toBeVisible();
  await expect(page.getByText("Evidence: https://provider.example/re_7")).toBeVisible();
  await expect(page.getByRole("button", { name: "Record the outcome" })).toHaveCount(0);
});

test("a developer can look but not decide", async ({ page }) => {
  const action = await register(8000);
  await page.goto(`/actions/${action.id}`);
  await signIn(page, "DEVELOPER");
  await expect(page.getByText("Waiting for an operator")).toBeVisible();
  await expect(page.getByRole("link", { name: "Review the request" })).toHaveCount(0);
  await page.getByRole("link", { name: /^Requested/ }).click();
  await expect(page.getByText("Only operators and administrators can decide")).toBeVisible();
  await expect(page.getByLabel("Reason")).toHaveCount(0);
});

test("signing in and out", async ({ page, context }) => {
  const response = await page.goto("/sign-in?next=//evil.example/");
  expect(response?.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
  await page.getByLabel("Email").fill(env("ATLAS_TEST_OPERATOR_EMAIL"));
  await page.getByLabel("Password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("The email or password is wrong.")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue(env("ATLAS_TEST_OPERATOR_EMAIL"));
  await signIn(page, "OPERATOR");
  await expect(page).toHaveURL("/");

  const cookie = (await context.cookies()).find((item) => item.name === "atlas_session");
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax" });
  expect(await page.content()).not.toContain(cookie!.value);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  // The session has ended on the server too, not only in this browser.
  await context.addCookies([cookie!]);
  await page.goto("/actions");
  await expect(page).toHaveURL(/\/sign-in/);
});

test("a wrong address shows the not-found page", async ({ page }) => {
  await page.goto("/actions/not-an-id");
  await signIn(page, "OPERATOR");
  await expect(page.getByRole("heading", { name: "Not found in this project" })).toBeVisible();
  await page.goto(`/approvals/${crypto.randomUUID()}`);
  await expect(page.getByRole("heading", { name: "Not found in this project" })).toBeVisible();
});
