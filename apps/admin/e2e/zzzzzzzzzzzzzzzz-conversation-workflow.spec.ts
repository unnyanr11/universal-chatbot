import { test, expect } from "@playwright/test";

test("configure a phrase and execute a published workflow inside the guest widget", async ({
  page,
  request,
}) => {
  test.setTimeout(90_000);
  const login = await request.post("/v1/sessions", {
    data: { email: "owner@cedar.example", password: "synthetic-e2e-password" },
  });
  const headers = {
    Authorization: "Bearer " + (await login.json()).access_token,
  };
  const projects = await (
    await request.get("/v1/projects", { headers })
  ).json();
  const project = projects.items[0].id;
  const assistantResponse = await request.post(
    `/v1/projects/${project}/assistants`,
    { headers, data: { name: "Flow acceptance" } },
  );
  expect(assistantResponse.status()).toBe(201);
  const assistant = (await assistantResponse.json()).id;
  const workflowResponse = await request.post(
    `/v1/projects/${project}/workflows`,
    {
      headers,
      data: {
        name: "Visitor feedback acceptance",
        nodes: [
          {
            type: "collect",
            key: "satisfied",
            label: "Are you satisfied?",
            value_type: "boolean",
          },
          {
            type: "branch",
            key: "satisfied",
            equals: true,
            target: 2,
            else_target: 3,
          },
          {
            type: "message",
            key: "reply",
            arguments: { value: "Thank you for your feedback." },
            next_target: 4,
          },
          {
            type: "message",
            key: "reply",
            arguments: { value: "Sorry to hear that." },
          },
          { type: "end" },
        ],
      },
    },
  );
  expect(workflowResponse.status()).toBe(201);
  const workflow = (await workflowResponse.json()).id;
  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  await page
    .getByRole("combobox", { name: "Assistant", exact: true })
    .selectOption(assistant);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Add conversation trigger" }).click();
  await page.getByLabel("Starting phrase 1").fill("Give feedback");
  await page
    .getByRole("combobox", { name: "Matching mode 1" })
    .selectOption("intent");
  await page.getByLabel(/Alternative phrases 1/).fill("share my feedback");
  await page
    .getByLabel("Test a visitor message")
    .fill("I would like to share my feedback");
  await page.getByRole("button", { name: "Test matching" }).click();
  await expect(
    page.getByText("Matches: Give feedback (version 1)"),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Workflow version 1" })
    .selectOption(workflow + ":1");
  await page.getByLabel(/Website domains allowed/).fill("127.0.0.1:8000");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Publish saved draft" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Publish saved draft" }).click();
  await expect(
    page.getByText(/Published. Your enabled website chat/),
  ).toBeVisible();
  const enabled = await request.put(`/v1/assistants/${assistant}/integration`, {
    headers,
    data: { revision: 0, enabled: true, daily_limit: 100 },
  });
  expect(enabled.status()).toBe(200);
  await page.goto("/demo-embed.html?public=1");
  await page.getByLabel("Assistant ID").fill(assistant);
  await page.getByRole("button", { name: "Load widget" }).click();
  await page.getByRole("button", { name: "Chat with us" }).click();
  const frame = page.frameLocator('iframe[title="Business assistant"]');
  await expect(
    frame.getByRole("heading", { name: "Flow acceptance" }),
  ).toBeVisible();
  await frame
    .getByLabel("Your question")
    .fill("I would like to share my feedback");
  await frame.getByRole("button", { name: "Send message" }).click();
  await expect(frame.getByRole("log")).toContainText("Are you satisfied?");
  await frame.getByLabel("Your question").fill("yes");
  await frame.getByRole("button", { name: "Send message" }).click();
  await expect(frame.getByRole("log")).toContainText(
    "Thank you for your feedback.",
  );
});
