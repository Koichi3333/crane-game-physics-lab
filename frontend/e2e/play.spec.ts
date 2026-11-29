import { expect, test, type Page } from "@playwright/test";

type CraneState = { phase: string; coins_used: number; claw: { x: number; y: number }; controls_enabled: boolean };

const craneState = (page: Page) => page.evaluate(() => (window as unknown as { __craneState?: CraneState }).__craneState);

test("coin -> aim -> drop -> result -> next coin, then reload keeps the session", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 30_000 });

  // C01: no controls before a coin
  await expect(page.locator("#drop")).toBeDisabled();
  await expect(page.locator("#coins")).toHaveText("0");

  // the WebGL canvas really renders the stage (not a blank frame)
  await page.waitForTimeout(1500);
  const shot = await page.locator("#viewport canvas").screenshot({ path: "test-results/01_wait_coin.png" });
  expect(shot.length).toBeGreaterThan(20_000);

  // C02: one coin -> AIM, counter +1
  await page.locator("#coin").click();
  await expect(page.locator("#drop")).toBeEnabled();
  await expect(page.locator("#coins")).toHaveText("1");
  await expect(page.locator("#coin")).toBeDisabled(); // C03: no second coin during the play

  // the AIM countdown is shown and runs down from the timeout
  await expect(page.locator("#timer")).toBeVisible();
  const secs = Number(await page.locator("#timer-value").textContent());
  expect(secs).toBeGreaterThan(0);
  expect(secs).toBeLessThanOrEqual(30);

  // aim: hold right and back for a while; the claw moves
  const before = await craneState(page);
  await page.keyboard.down("ArrowRight");
  await page.keyboard.down("ArrowUp");
  await page.waitForTimeout(1200);
  await page.keyboard.up("ArrowRight");
  await page.keyboard.up("ArrowUp");
  await page.waitForTimeout(400);
  const after = await craneState(page);
  expect(after!.claw.x).toBeGreaterThan(before!.claw.x + 0.05);
  expect(after!.claw.y).toBeGreaterThan(before!.claw.y + 0.05);

  await page.keyboard.press("Space");
  await expect(page.locator("#drop")).toBeDisabled();
  await expect(page.locator("#timer")).toBeHidden();
  await page.waitForTimeout(1500);
  await page.locator("#viewport canvas").screenshot({ path: "test-results/02_running.png" });

  // C04: back to WAIT_COIN after the automatic run
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 60_000 });
  expect((await craneState(page))!.phase).toBe("WAIT_COIN");
  await expect(page.locator("#coins")).toHaveText("1");

  // C05: opening the page again in the same tab resumes the session without charging
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 30_000 });
  await expect(page.locator("#coins")).toHaveText("1");

  // next coin works
  await page.keyboard.press("KeyC");
  await expect(page.locator("#coins")).toHaveText("2");
  await page.screenshot({ path: "test-results/03_full_page.png" });
  expect(errors).toEqual([]);
});
