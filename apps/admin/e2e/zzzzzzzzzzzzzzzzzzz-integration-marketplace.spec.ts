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
  await market
    .getByRole("button", { name: /Google Sheets \(native\)/ })
    .click();
  await market
    .getByLabel("Spreadsheet link or ID")
    .fill(
      "https://docs.google.com/spreadsheets/d/synthetic_sheet_id/edit#gid=0",
    );
  await market.getByLabel("Single cell").fill("B2:B3");
  await market
    .getByRole("button", { name: "Download Sheets configuration" })
    .click();
  await expect(market.getByRole("alert")).toContainText(
    "Ranges are not supported",
  );
  await market.getByLabel("Single cell").fill("B2");
  const sheetsDownload = page.waitForEvent("download");
  await market
    .getByRole("button", { name: "Download Sheets configuration" })
    .click();
  const sheetsConfig = JSON.parse(
    await readFile(await (await sheetsDownload).path(), "utf8"),
  );
  expect(sheetsConfig).toEqual({
    kind: "google_sheets",
    id: "google-sheets",
    project_id: entry.project_id,
    name: "Google Sheets",
    spreadsheet_id: "synthetic_sheet_id",
    sheet_name: "Sheet1",
    cell: "B2",
    credential_env: "SHEETS_SERVICE_ACCOUNT_1",
  });
  await expect(
    market.getByText(
      "Configuration downloaded. Authorization is still required.",
    ),
  ).toBeVisible();

  await market
    .getByRole("button", { name: /Google Calendar \(native\)/ })
    .click();
  await market
    .getByLabel("Calendar ID")
    .fill("business@group.calendar.google.com");
  await market.getByLabel("Availability window (minutes)").fill("60");
  const calendarDownload = page.waitForEvent("download");
  await market
    .getByRole("button", { name: "Download Calendar configuration" })
    .click();
  const calendarConfig = JSON.parse(
    await readFile(await (await calendarDownload).path(), "utf8"),
  );
  expect(calendarConfig).toEqual({
    kind: "google_calendar",
    id: "google-calendar",
    project_id: entry.project_id,
    name: "Google Calendar availability",
    calendar_id: "business@group.calendar.google.com",
    minutes: 60,
    credential_env: "CALENDAR_SERVICE_ACCOUNT_1",
  });
  await market.getByRole("button", { name: /WooCommerce \(native\)/ }).click();
  await market
    .getByLabel("Public store URL")
    .fill("https://shop.example.test/store/");
  await market.getByLabel("Published product ID").fill("42");
  const storeDownload = page.waitForEvent("download");
  await market
    .getByRole("button", { name: "Download WooCommerce configuration" })
    .click();
  const storeConfig = JSON.parse(
    await readFile(await (await storeDownload).path(), "utf8"),
  );
  expect(storeConfig).toEqual({
    kind: "woocommerce",
    id: "woocommerce-stock",
    project_id: entry.project_id,
    name: "WooCommerce inventory",
    store_url: "https://shop.example.test/store",
    product_id: 42,
  });
  await market
    .getByLabel("Allow visitors to read this non-sensitive value")
    .check();
  await market.getByLabel("Daily public lookup limit").fill("25");
  await market.getByLabel("Public result cache (seconds)").fill("60");
  const approvedDownload = page.waitForEvent("download");
  await market
    .getByRole("button", { name: "Download WooCommerce configuration" })
    .click();
  const approvedConfig = JSON.parse(
    await readFile(await (await approvedDownload).path(), "utf8"),
  );
  expect(approvedConfig).toEqual({
    ...storeConfig,
    public_read: { daily_limit: 25, cache_seconds: 60 },
  });
  expect(catalogReads).toBe(1);
  expect(unexpected).toEqual([]);
});
