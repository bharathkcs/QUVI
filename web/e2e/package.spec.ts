import { apiLogin, checkA11y, DEMO_TIMEOUT, expect, fixturePdf, loadDemo, newEmail, ownerTest as test, pendingAward, settle, openProject } from "./fixtures";

test("package page: recommendation, decision record and waterfall step opens the evidence with a box", async ({ page, owner }) => {
  await page.goto(`/package/?id=${owner.packageId}`);
  await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  await expect(page.locator("#recommendation")).toBeVisible();
  await expect(page.locator("#rec-lock")).toContainText("Nothing is awarded until you confirm");
  await expect(page.locator("#confirm-award")).toBeVisible();
  await page.getByRole("tab", { name: "Compare & award" }).click();
  const wf = page.locator("#waterfall");
  await expect(wf).toBeVisible();
  await settle(page);
  await checkA11y(page, "package");

  const step = wf.locator("button.wf-btn[title='See the line in the document']").first();
  await step.click();
  const drawer = page.locator("#drawer");
  await expect(drawer).toBeVisible();
  await drawer.getByText("Show the page").click();             // the page is folded under the quoted line
  const img = drawer.locator(".pdfpage img");
  await expect(img).toBeVisible();
  await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
  await expect(drawer.locator(".pdfpage .hl").first()).toBeVisible();
  await checkA11y(page, "evidence drawer");
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
});

test("decision: STALE banner blocks the award until the new inputs are approved, then the owner awards", async ({ page, owner, baseURL }) => {
  test.setTimeout(DEMO_TIMEOUT + 90_000);
  const api = await apiLogin(String(baseURL), owner.email);
  const demo = await loadDemo(api, "recorded");
  const award = await pendingAward(api, demo.projectId);
  expect((await api.post(`/api/v1/decisions/${award.id}/approve`, { data: { role: "project_manager" } })).status()).toBe(200);
  const up = await api.post(`/api/v1/packages/${demo.packageId}/bids/upload`, {
    multipart: { vendor_name: award.subject.recommended, file: fixturePdf("corrected_bid_SYNTHETIC.pdf") } });
  expect(up.status()).toBe(200);
  await api.dispose();

  await openProject(page, demo.projectId);
  await page.goto(`/package/?id=${demo.packageId}`);
  const banner = page.locator("#stale-banner");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("The inputs changed after this recommendation.");
  await expect(page.locator("#confirm-award")).toBeDisabled();
  await settle(page);
  await checkA11y(page, "package (stale)");

  await banner.getByRole("button", { name: "Review and approve the new inputs" }).click();
  await expect(banner).toHaveCount(0);
  await expect(page.locator("#confirm-award")).toBeEnabled();
  await page.locator("#confirm-award").click();
  await expect(page.getByText("Award confirmed.", { exact: false })).toBeVisible();
  await expect(page.locator(".rec-done")).toContainText("Awarded to");
});

test("viewer: the award is refused with a clear message", async ({ page, owner, baseURL, guard }) => {
  guard.expect({ status: 403, url: /\/api\/v1\/decisions$/ });
  const viewerEmail = newEmail("viewer");
  const viewer = await apiLogin(String(baseURL), viewerEmail);          // must have signed in once before an invite
  const ownerApi = await apiLogin(String(baseURL), owner.email);
  const inv = await ownerApi.post(`/api/v1/projects/${owner.projectId}/members`, { data: { email: viewerEmail, role: "viewer" } });
  expect(inv.status()).toBeLessThan(300);
  await ownerApi.dispose();
  const state = await viewer.storageState();
  await viewer.dispose();

  await page.context().clearCookies();
  await page.context().addCookies(state.cookies);
  await openProject(page, owner.projectId);
  await page.goto(`/package/?id=${owner.packageId}`);
  await expect(page.getByRole("heading", { name: /SWG-01/ })).toBeVisible();
  await page.locator("#confirm-award").click();
  await expect(page.locator(".toast.bad")).toBeVisible();
  await expect(page.locator(".toast.bad")).toContainText(/permission|viewer|not allowed|cannot|owner|approver/i);
});
