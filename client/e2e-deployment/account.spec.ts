import { expect, test } from "@playwright/test";

test("sign in over HTTPS and choose a new password", async ({ page, context }) => {
  const old = process.env.ATLAS_PASSWORD ?? "";
  const signIn = async (password: string) => {
    await page.getByLabel("Email").fill("sam@acme.example");
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
  };
  await page.goto("/account");
  await signIn(old);
  await expect(page.getByRole("heading", { name: "Your account" })).toBeVisible();
  const [cookie] = (await context.cookies()).filter((item) => item.name === "atlas_session");
  expect(cookie).toMatchObject({ secure: true, httpOnly: true, sameSite: "Lax" });

  const change = async (current: string, repeated: string) => {
    await page.getByLabel("Current password").fill(current);
    await page.getByLabel("New password", { exact: true }).fill("correct horse battery");
    await page.getByLabel("Repeat the new password").fill(repeated);
    await page.getByRole("button", { name: "Change password" }).click();
  };
  await change(old, "something else");
  await expect(page.getByText("The new passwords are different")).toBeVisible();
  await change("wrong", "correct horse battery");
  await expect(page.getByText("The current password is wrong.")).toBeVisible();
  await change(old, "correct horse battery");
  await expect(page.getByText("Your password was changed")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(old);
  await expect(page.getByText("The email or password is wrong.")).toBeVisible();
  await signIn("correct horse battery");
  await expect(page.getByRole("link", { name: "Approvals" })).toBeVisible();
});
