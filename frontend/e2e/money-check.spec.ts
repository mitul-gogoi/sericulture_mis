/**
 * Confirms money still renders correctly after the NUMERIC(14,2) migration.
 *
 * The specific risk being tested: if a monetary value ever reached the browser as a JSON
 * *string* rather than a number, YieldMatrixTable's fmt() would silently render "0"
 * (Number.isFinite("14885.7") is false) instead of throwing. That is a wrong number shown
 * confidently, which is worse than a crash -- so it is checked here rather than reasoned about.
 *
 *   npx playwright test e2e/money-check.spec.ts --project=chromium
 */
import { test, expect, Page } from "@playwright/test";

const CRED = {
  mobile: process.env.SA_MOBILE || "",
  password: process.env.SA_PASSWORD || "",
};

async function login(page: Page) {
  expect(CRED.mobile, "SA_MOBILE/SA_PASSWORD must come from the environment").not.toBe("");
  await page.goto("/login");
  await page.waitForSelector('[data-testid="login-submit"]', { state: "visible", timeout: 60000 });
  await page.locator('[data-testid="login-mobile"]').fill(CRED.mobile);
  await page.locator('[data-testid="login-password"]').fill(CRED.password);
  await page.locator('[data-testid="login-submit"]').click();
  await page.waitForURL("**/dashboard", { timeout: 90000 });
}

test.use({ viewport: { width: 1600, height: 1000 } });

test("money renders as numbers, not zeros or strings", async ({ page }) => {
  test.setTimeout(5 * 60 * 1000);

  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  // The district boundary GeoJSON is deliberately not in the repo -- the map has a
  // designed fallback for it -- so its 404 is expected and not a regression.
  const KNOWN_ABSENT = "/geo/assam-districts.json";
  const failed: string[] = [];
  page.on("response", (r) => {
    if (r.status() >= 400 && !r.url().includes(KNOWN_ABSENT)) failed.push(`${r.status()} ${r.url()}`);
  });

  await login(page);

  // Capture the raw JSON the browser actually receives, not what we think it receives.
  const wire = page.waitForResponse(
    (r) => r.url().includes("/reports/analytics/yield-matrix") && r.status() === 200,
    { timeout: 90000 },
  );
  // A month the seeded training data actually covers -- the page otherwise defaults to
  // the current month, which may legitimately have no production recorded yet.
  await page.goto("/yields?month=2026-08");
  await page.waitForLoadState("networkidle").catch(() => {});
  const body = await (await wire).json();

  const item = (body.items || []).find(
    (i: any) => Object.values(i.output || {}).some((c: any) => Number(c.earning) > 0),
  );
  expect(item, "no row with a non-zero earning to check").toBeTruthy();

  const cell: any = Object.values(item.output).find((c: any) => Number(c.earning) > 0);
  // eslint-disable-next-line no-console
  console.log(`  wire: earning=${JSON.stringify(cell.earning)} (${typeof cell.earning}), ` +
              `sold_rate=${JSON.stringify(cell.sold_rate)} (${typeof cell.sold_rate})`);

  expect(typeof cell.earning, "earning must arrive as a JSON number").toBe("number");
  if (cell.sold_rate !== null) {
    expect(typeof cell.sold_rate, "sold_rate must arrive as a JSON number").toBe("number");
  }

  // And that the rendered table actually shows it, rather than fmt()'s "0" fallback.
  const shown = String(cell.earning);
  const rendered = await page.locator("table.seri-table").first().innerText();
  const wanted = shown.replace(/\.0+$/, "");
  expect(rendered, `table should contain the earning ${wanted}`).toContain(wanted);
  // eslint-disable-next-line no-console
  console.log(`  rendered: table contains "${wanted}"`);

  expect(failed, "unexpected failed requests on /yields").toEqual([]);
});
