import { apiLogin, checkA11y, expect, fixturePdf, newEmail, openProject, settle, test } from "./fixtures";

/** TRACK03 Step 2: an email no package claims waits in the Intake inbox; one click files it as a bid. */
test("intake inbox: an unmatched email is assigned to a package from the page", async ({ page, baseURL }) => {
  test.setTimeout(120_000);
  const api = await apiLogin(String(baseURL), newEmail("inbox"));
  const proj = await (await api.post("/api/v1/projects", { data: { name: "Inbox e2e", site_city: "Austin", currency: "USD" } })).json();
  const pkg = await (await api.post(`/api/v1/projects/${proj.id}/packages`, { data: { code: "TRF-IN1", title: "Pad-mount transformer" } })).json();
  const meta = JSON.stringify({ project_id: proj.id, provider_message_id: `e2e-${Date.now()}`, sender: "quotes@stranger.example", subject: "Our offer", body: "Price attached." });
  const r = await api.post(`/api/v1/intake/email?meta=${encodeURIComponent(meta)}`, { multipart: { files: fixturePdf("own_bid_SYNTHETIC.pdf") } });
  expect(r.status()).toBe(200);
  const state = await api.storageState();
  await api.dispose();
  await page.context().addCookies(state.cookies);
  await openProject(page, proj.id);

  await page.goto("/inbox/");
  await expect(page.getByRole("heading", { name: "Intake inbox" })).toBeVisible();
  const row = page.getByRole("row", { name: /Our offer/ });
  await expect(row).toContainText("Which package?");
  await settle(page);
  await checkA11y(page, "intake inbox");
  await row.click();
  const form = page.locator("form.inbox-assign");
  await form.getByLabel("Package").selectOption(pkg.id);
  await form.getByLabel("Supplier name").fill("Stranger Electric");
  await form.getByRole("button", { name: "Assign to package" }).click();
  await expect(page.getByText("Filed as a bid.").first()).toBeVisible();
  await expect(page.getByRole("row", { name: /Our offer/ })).toContainText("Filed");
});
