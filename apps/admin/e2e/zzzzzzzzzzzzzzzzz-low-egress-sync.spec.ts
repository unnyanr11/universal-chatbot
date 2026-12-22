import { expect, test } from "@playwright/test";

test("public appearance revalidates on reload and Studio configuration returns 304", async ({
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
  const created = await request.post(`/v1/projects/${project}/assistants`, {
    headers,
    data: { name: "Low egress widget" },
  });
  expect(created.status()).toBe(201);
  const assistant = (await created.json()).id;
  const root = `/v1/assistants/${assistant}`;
  const configuration = await (
    await request.get(root + "/configuration", { headers })
  ).json();
  const saved = await request.put(root + "/configuration", {
    headers,
    data: {
      revision: configuration.revision,
      configuration: configuration.configuration,
    },
  });
  expect(saved.status()).toBe(200);
  expect(
    (
      await request.post(root + "/publish", {
        headers,
        data: { revision: (await saved.json()).revision },
      })
    ).status(),
  ).toBe(200);
  expect(
    (
      await request.put(root + "/integration", {
        headers,
        data: { revision: 0, enabled: true, daily_limit: 100 },
      })
    ).status(),
  ).toBe(200);

  const sessionPath = `/v1/public/assistants/${assistant}/sessions`;
  const firstResponse = page.waitForResponse((r) =>
    r.url().endsWith(sessionPath),
  );
  await page.goto(`/chat.html?assistant=${assistant}`);
  const first = await (await firstResponse).json();
  expect(first.configuration.name).toBe("Low egress widget");
  await expect(
    page.getByRole("heading", { name: "Low egress widget" }),
  ).toBeVisible();
  const cached = await page.evaluate(() =>
    JSON.parse(sessionStorage.getItem("uc:public-appearance:v1")!),
  );
  expect(Object.keys(cached).sort()).toEqual([
    "assistant",
    "configuration",
    "etag",
  ]);
  expect(JSON.stringify(cached)).not.toContain(first.access_token);
  const secondResponse = page.waitForResponse((r) =>
    r.url().endsWith(sessionPath),
  );
  await page.reload();
  const second = await (await secondResponse).json();
  expect(second.configuration_unchanged).toBe(true);
  expect(second.configuration).toBeNull();
  await expect(
    page.getByRole("heading", { name: "Low egress widget" }),
  ).toBeVisible();

  await page.goto("/");
  await page.getByLabel("Email", { exact: true }).fill("owner@cedar.example");
  await page
    .getByLabel("Password", { exact: true })
    .fill("synthetic-e2e-password");
  await page.getByRole("button", { name: "Open workspace" }).click();
  const selectedResponse = page.waitForResponse(
    (r) => r.url().endsWith(root + "/configuration") && r.status() === 200,
  );
  await page
    .getByRole("combobox", { name: "Assistant", exact: true })
    .selectOption(assistant);
  await selectedResponse;
  const conditional = page.waitForResponse(
    (r) => r.url().endsWith(root + "/configuration") && r.status() === 304,
  );
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await conditional;
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue(
    "Low egress widget",
  );
});
