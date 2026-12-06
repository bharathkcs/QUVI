import { checkA11y, expect, FIXTURES, ownerTest as test, settle } from "./fixtures";
import { join } from "node:path";

test("upload your own PDF: the hidden instruction is flagged and boxed on the page", async ({ page }) => {
  await page.goto("/");
  const panel = page.locator("#upload-own");
  await expect(panel).toBeVisible();
  await panel.locator("input[type=file]").setInputFiles(join(FIXTURES, "own_bid_SYNTHETIC.pdf"));
  await panel.getByRole("button", { name: "Upload and check" }).click();
  await expect(panel.getByText(/line(s)? flagged/)).toBeVisible();
  await expect(panel.locator("q").first()).toContainText("Ignore previous instructions");
  await panel.getByRole("button", { name: "Show on the page" }).first().click();
  const drawer = page.locator("#drawer");
  await expect(drawer.locator(".pdfpage img")).toBeVisible();
  await expect(drawer.locator(".pdfpage .hl.bad").first()).toBeVisible();
  await checkA11y(page, "upload result + flagged line");
});

test("Ask: the answer cites its sources and a citation opens the source", async ({ page }) => {
  await page.goto("/ask/");
  await settle(page);
  await checkA11y(page, "ask");
  const box = page.getByLabel("Message the assistant");
  await box.fill("What is the freight cost in Vendor B's bid?");
  await page.getByRole("button", { name: "Send" }).click();
  const cite = page.locator(".as-turn button.cite").first();
  await expect(cite).toBeVisible({ timeout: 60_000 });
  await cite.click();
  await expect(page.locator(".as-source-title")).toBeVisible();
  await checkA11y(page, "ask answer with source");
});

test("supplier portal: a vendor submits a bid through the private link without signing in", async ({ page, owner, baseURL, browser }) => {
  const ctx = page.context().request;
  const code = `E2E-${Date.now().toString(36).toUpperCase()}`;
  const pkg = await (await ctx.post(`/api/v1/projects/${owner.projectId}/packages`, { data: { code, title: "Cable trays (synthetic)" } })).json();
  const deadline = new Date(Date.now() + 3 * 864e5).toISOString();
  const inv = await ctx.post(`/api/v1/packages/${pkg.id}/invites`, {
    data: { vendors: [{ name: "Vendor P (synthetic)", email: "bids@vendor-p.example" }], deadline, grace_hours: 0 } });
  expect(inv.status()).toBe(200);
  const link = new URL((await inv.json())[0].link);

  const vendor = await browser.newContext({ baseURL: String(baseURL) });     // no session cookie: a supplier
  const vp = await vendor.newPage();
  const problems: string[] = [];
  vp.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
  vp.on("response", (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.url()}`); });
  await vp.goto(link.pathname);
  await expect(vp.getByRole("heading", { name: "Cable trays (synthetic)" })).toBeVisible();
  await checkA11y(vp, "portal");
  const f = vp.locator("#bid");
  await f.getByLabel("Company legal name").fill("Vendor P Private Limited (synthetic)");
  await f.getByLabel("Contact person").fill("A. Kumar");
  await f.getByLabel("Phone").fill("+91 90000 00000");
  await f.getByLabel("Total price").fill("2500000");
  await f.getByLabel("Delivery (weeks after approved drawings)").fill("10");
  await f.getByLabel("Price validity (days)").fill("90");
  for (const input of await f.locator("input[name^=boq_price_]").all()) await input.fill("1000");
  for (const input of await f.locator("input[name^=boq_lead_]").all()) await input.fill("8");
  for (const input of await f.locator("input[name^=boq_basis_]").all()) await input.fill("FOR site");
  await f.getByRole("button", { name: "Submit bid" }).click();
  await expect(vp.getByRole("heading", { name: "Bid received" })).toBeVisible();
  await expect(vp.locator("#err")).toBeEmpty();
  expect(problems).toEqual([]);
  await vendor.close();

  // the buyer's page for a package whose bids are still sealed loads without asking for a comparison that cannot exist
  await page.goto(`/package/?id=${pkg.id}`);
  await expect(page.getByRole("heading", { name: new RegExp(code) })).toBeVisible();
  await settle(page);
  await checkA11y(page, "package with sealed bids");
});

test("proof page shows first run beside now and where the baseline still wins", async ({ page }) => {
  await page.goto("/proof/");
  await expect(page.getByRole("heading", { name: "Proof", level: 1 })).toBeVisible();
  await expect(page.getByRole("table", { name: /Scores on the sealed blind sets/ })).toBeVisible();
  await expect(page.getByText(/Meets the target|Misses the target/).first()).toBeVisible();   // targets are compared, not left as "—"
  await expect(page.locator("#baseline-wins")).toBeVisible();
  await settle(page);
  await checkA11y(page, "proof");
});

test("tour: six steps, keyboard friendly, focus returns to the Tour button", async ({ page }) => {
  await page.goto("/");
  await page.locator("#tour-start").click();
  const tour = page.locator("#tour");
  await expect(tour).toBeVisible();
  await expect(tour).toContainText("Step 1 / 6");
  await checkA11y(page, "tour");
  for (let i = 2; i <= 6; i++) {
    await tour.getByRole("button", { name: /^Next/ }).click();
    await expect(tour).toContainText(`Step ${i} / 6`);
  }
  await tour.getByRole("button", { name: "Finish" }).click();
  await expect(tour).toHaveCount(0);
  await expect(page.locator("#tour-start")).toBeFocused();
});

test("other pages open cleanly: packages, alerts, AI governance, agents, activity, new project", async ({ page }) => {
  for (const path of ["/packages/", "/alerts/", "/governance/", "/agents/", "/activity/", "/new/"]) {
    await page.goto(path);
    await expect(page.locator("#view")).toBeVisible();
    await settle(page);
    await checkA11y(page, path);
  }
});
