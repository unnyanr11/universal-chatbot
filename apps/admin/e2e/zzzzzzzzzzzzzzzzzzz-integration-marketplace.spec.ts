import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

test("integration recipe setup and export never execute external requests or write configuration", async ({
  page,
}) => {
  let catalogReads = 0;
  const unexpected: string[] = [];
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.hostname !== "127.0.0.1") {
      unexpected.push(request.url());
      return route.abort();
    }
    if (
      url.pathname.endsWith("/rest-connections") &&
      request.method() === "GET"
    )
      catalogReads++;
    else if (url.pathname.includes("/rest-connections"))
      unexpected.push(request.method() + " " + url.pathname);
    return route.continue();
  });
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByRole("button", { name: "Tools", exact: true }).click();
  const market = page.getByRole("region", { name: "Integration marketplace" });
  await expect(market).toBeVisible();
  await market.getByRole("button", { name: /Spreadsheets/ }).click();
  await market.getByRole("button", { name: "Check sample locally" }).click();
  await expect(market.getByText("Valid sample value: 12")).toBeVisible();
  await market
    .getByLabel("Approved HTTPS endpoint")
    .fill("https://example.test/status?token=bad");
  await market
    .getByRole("button", { name: "Download connection configuration" })
    .click();
  await expect(market.getByRole("alert")).toContainText(
    "fixed public HTTPS hostname",
  );
  await market
    .getByLabel("Approved HTTPS endpoint")
    .fill("https://example.test/status");
  await market.getByLabel("Credential slot").selectOption("REST_TOKEN_1");
  const downloadPromise = page.waitForEvent("download");
  await market
    .getByRole("button", { name: "Download connection configuration" })
    .click();
  const download = await downloadPromise;
  const entry = JSON.parse(await readFile(await download.path(), "utf8"));
  expect(entry).toEqual({
    id: "spreadsheet",
    project_id: expect.any(String),
    name: "Spreadsheets",
    url: "https://example.test/status",
    field: "stock_count",
    token_env: "REST_TOKEN_1",
  });
  await expect(
    market.getByText("Configuration downloaded. It has not been installed."),
  ).toBeVisible();
  expect(catalogReads).toBe(1);
  expect(unexpected).toEqual([]);
});
