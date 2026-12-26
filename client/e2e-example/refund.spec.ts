import { execFile } from "node:child_process";
import path from "node:path";
import { promisify } from "node:util";

import { expect, test } from "@playwright/test";

const run = promisify(execFile);

async function compose(...args: string[]): Promise<string> {
  const cwd = path.join(__dirname, "../../examples/customer-support-agent");
  return (await run("docker", ["compose", ...args], { cwd })).stdout;
}

const agent = (...args: string[]) => compose("run", "--rm", "-T", "agent", ...args);

/** The end-to-end flow in section 30 of the blueprint. */
test("a refund is approved, paid, lost, and found again", async ({ page }) => {
  const details = await compose("exec", "-T", "server", "cat", "/setup/operator");
  const [, email, password] = /Email: +(\S+)\s+Password: +(\S+)/.exec(details) ?? [];
  const order = `INV-${Date.now()}`;

  await agent("fail-next", "commit-then-timeout");
  const reply = agent("ask", "--case", order, `Refund 35.00 for ${order}`);

  await page.goto("/approvals");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const request = page.getByRole("row", { name: order }).or(
    page.getByRole("listitem").filter({ hasText: order }),
  );
  await request.first().getByRole("link").first().click(); // the list refreshes by itself
  await page.getByLabel("Reason").fill("The parcel was lost.");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Approved" })).toBeVisible();

  expect(await reply).toContain("To the customer: Your refund is on its way.");
  await page.goto(`/actions?search=${order}`);
  await page.getByRole("link", { name: "payments.refund" }).click();
  await expect(page.getByText("It happened, and it cannot run again.")).toBeVisible();
  await expect(page.getByText("Looked up at the provider")).toBeVisible();
  const history = page.locator("section", { hasText: "History" }).getByRole("listitem");
  await expect(history).toHaveCount(7);
  await page.screenshot({ path: "test-results/refund.png", fullPage: true });

  const paid = await compose("logs", "--no-log-prefix", "provider");
  expect(paid.split("\n").filter((line) => line.includes(order))).toHaveLength(1);
});
