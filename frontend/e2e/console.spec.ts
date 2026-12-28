import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

test("admin can inspect routes, stream a completion and revoke a new credential", async ({
  page,
}) => {
  const password =
    process.env.E2E_PASSWORD ??
    readFileSync("../backend/data/bootstrap.txt", "utf8").trim();
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(err.message));
  const capture = async (name: string) => {
    if (process.env.CAPTURE_DEMO !== "1") return;
    await expect(page.getByRole("status")).toHaveCount(0);
    await page.evaluate(() => document.fonts.ready);
    await page.mouse.move(0, 0);
    await page.screenshot({
      path: "../docs/assets/" + name + ".png",
      fullPage: true,
      animations: "disabled",
    });
  };
  const nav = async (name: string) => {
    await page
      .getByRole("navigation")
      .getByRole("button", { name, exact: true })
      .click();
  };
  await page.goto("/");
  await page.getByLabel("Email address").fill("admin@example.test");
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Active models")).toBeVisible();
  await nav("Models");
  await expect(
    page.getByText("tiny-ngram", { exact: true }).first(),
  ).toBeVisible();
  await page.getByLabel("Status", { exact: true }).selectOption("ready");
  await capture("models");
  await page.getByLabel("Status", { exact: true }).selectOption("");
  const testName = "demo/revision-test-" + Date.now();
  await page.getByRole("button", { name: "Register model" }).click();
  await page.getByLabel("Model ID").fill(testName);
  await page.getByLabel("Upstream ID or path").fill("tiny-ngram");
  await page.getByRole("button", { name: "Save model" }).click();
  const modelRow = page.locator("tbody tr").filter({ hasText: testName });
  await expect(modelRow).toContainText("ready");
  await modelRow.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Version").fill("2");
  await page.getByRole("checkbox", { name: "Active" }).uncheck();
  await page.getByRole("button", { name: "Save model" }).click();
  await expect(modelRow).toContainText("inactive");
  await modelRow.getByTitle("Revision history").click();
  await expect(
    page
      .getByRole("dialog")
      .locator("section h2")
      .filter({ hasText: "Revision " }),
  ).toHaveCount(2);
  await page.getByLabel("Close dialog").click();
  await nav("Backends");
  await page.getByRole("button", { name: "Probe endpoint" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("tiny-ngram");
  await page.getByLabel("Close dialog").click();
  await nav("Playground");
  await page
    .getByLabel("Message", { exact: true })
    .fill("How does the gateway route an inference request?");
  await page.getByLabel("Send message").click();
  await expect(page.getByText(/Streamed/)).toBeVisible();
  await expect(page.locator(".turn")).toHaveCount(2);
  await capture("inference");
  await nav("Overview");
  await page.getByLabel("Time range").selectOption("15");
  await expect(page.locator("tbody tr").first()).toContainText("200");
  await expect(page.locator(".chart").first()).toBeVisible();
  await capture("overview");
  await nav("Analytics");
  await page.getByLabel("Time range").selectOption("15");
  await expect(page.getByText("Usage by model")).toBeVisible();
  await nav("Resources");
  await expect(page.getByText("RAM in use")).toBeVisible();
  await expect(page.locator(".chart").first()).toBeVisible();
  await expect(page.getByLabel("Show hardware details")).not.toBeChecked();
  await capture("monitoring");
  await nav("API keys");
  await page.getByRole("button", { name: "Create key" }).click();
  const keyName = "Demo / Browser test";
  await page.getByLabel("Key name").fill(keyName);
  await page.getByRole("button", { name: "Generate key" }).click();
  await expect(page.getByText("Save your key now")).toBeVisible();
  await page.getByLabel("Close dialog").click();
  const row = page
    .locator("tbody tr")
    .filter({ hasText: keyName })
    .filter({ hasText: "Active" })
    .first();
  await row.getByRole("button", { name: "Revoke" }).click();
  await page.getByRole("button", { name: "Revoke permanently" }).click();
  await expect(page.getByText("Key revoked")).toBeVisible();
  await expect(page.getByRole("status")).toHaveCount(0);
  if (process.env.CAPTURE_DEMO === "1")
    await page.getByLabel("Key status").selectOption("active");
  await expect(page.getByLabel("Show prefixes")).not.toBeChecked();
  await capture("keys");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Open navigation").click();
  await nav("Settings");
  await expect(page.getByText("Audit events")).toBeVisible();
  await page.getByLabel("Open navigation").click();
  await page.getByLabel("Sign out").click();
  await expect(page.getByLabel("Email address")).toBeVisible();
  expect(errors).toEqual([]);
});
