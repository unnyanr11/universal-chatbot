import { test, expect } from "@playwright/test";

test("owner publishes languages and guest selects one", async ({
  page,
  request,
}) => {
  test.setTimeout(90_000);
  const login = await request.post("/v1/sessions", {
    data: { email: "owner@cedar.example", password: "synthetic-e2e-password" },
  });
  const headers = {
    Authorization: `Bearer ${(await login.json()).access_token}`,
  };
  const project = (
    await (await request.get("/v1/projects", { headers })).json()
  ).items[0].id;
  const assistant = (
    await (
      await request.post(`/v1/projects/${project}/assistants`, {
        headers,
        data: { name: "Multilingual acceptance", welcome_message: "Welcome" },
      })
    ).json()
  ).id;
  const root = `/v1/assistants/${assistant}`;
  const uploaded = await request.post(root + "/documents", {
    headers,
    multipart: {
      file: {
        name: "hours-hi.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("दुकान सोमवार सुबह नौ बजे खुलती है।"),
      },
    },
  });
  expect(uploaded.status()).toBe(202);
  await expect
    .poll(
      async () =>
        (await (await request.get(root + "/documents", { headers })).json())
          .items[0]?.status,
      { timeout: 25000 },
    )
    .toBe("ready");
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page.getByLabel("Assistant", { exact: true }).selectOption(assistant);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByLabel("Add response language").selectOption("hi");
  await page.getByLabel("Default response language").selectOption("hi");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText(/Draft saved/)).toBeVisible();
  await page.getByRole("button", { name: "Publish saved draft" }).click();
  await expect(
    page.getByText(/Published. Your enabled website chat/),
  ).toBeVisible();
  expect(
    (
      await request.put(root + "/integration", {
        headers,
        data: { revision: 0, enabled: true, daily_limit: 100 },
      })
    ).status(),
  ).toBe(200);
  await page.goto(`/chat.html?assistant=${assistant}`);
  const language = page.getByLabel("AI answer language");
  await expect(language).toHaveValue("auto");
  await language.selectOption("hi");
  await page.getByLabel("Your question").fill("दुकान सोमवार कब खुलती है?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByRole("log")).toContainText("सुबह नौ बजे");
});
