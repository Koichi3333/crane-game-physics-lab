import { expect, test, type Page } from "@playwright/test";

type CraneState = {
  mode: string;
  time: number;
  phase: string;
  sim: { paused: boolean; speed: number };
  params: Record<string, number | number[]>;
  geom_offsets: Record<string, number[]>;
  contacts?: { body: string; force: number[] }[];
  coins_used: number;
};

const craneState = (page: Page) =>
  page.evaluate(() => (window as unknown as { __craneState?: CraneState }).__craneState!);

test("experiment mode: pause, single step, parameters and the contact view", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 30_000 });
  await expect(page.locator("#exp-panel")).toBeHidden(); // game mode: no parameters (spec §5)

  await page.locator(".settings summary").click();
  await page.locator("#mode-exp").click();
  await expect(page.locator("#exp-panel")).toBeVisible();
  await expect.poll(async () => (await craneState(page)).mode).toBe("experiment");

  // contacts are streamed: the box rests on the two bars
  await expect.poll(async () => (await craneState(page)).contacts?.length ?? 0).toBeGreaterThanOrEqual(2);
  await expect(page.locator("#contact-summary")).toContainText("contacts");

  // pause stops the simulation clock; one step advances it by one control tick
  await page.locator("#pause").click();
  await expect(page.locator("#paused-badge")).toBeVisible();
  await expect.poll(async () => (await craneState(page)).sim.paused).toBe(true);
  const t0 = (await craneState(page)).time;
  await page.waitForTimeout(500);
  expect((await craneState(page)).time).toBe(t0);
  await page.locator("#step").click();
  await expect.poll(async () => (await craneState(page)).time).toBeCloseTo(t0 + 0.02, 6);
  await page.locator("#pause").click(); // resume
  await expect(page.locator("#paused-badge")).toBeHidden();

  // change the bar gap and the prize mass, then apply (rebuilds the stage)
  await page.locator('input[data-path="bars.gap"]').fill("0.15");
  await page.locator('input[data-path="prizes.0.mass"]').fill("0.5");
  await page.locator("#apply").click();
  await expect.poll(async () => (await craneState(page)).params["bars.gap"]).toBeCloseTo(0.15, 6);
  const st = await craneState(page);
  expect(st.params["prizes.0.mass"]).toBeCloseTo(0.5, 6);
  expect(st.geom_offsets.bar_back[1]).toBeCloseTo(0.01, 6);
  await page.waitForTimeout(1000);
  await page.locator("#viewport canvas").screenshot({ path: "test-results/10_experiment.png" });

  // defaults restore the stage; game counters were never touched (C06)
  await page.locator("#defaults").click();
  await expect.poll(async () => (await craneState(page)).params["bars.gap"]).toBeCloseTo(0.13, 6);
  expect((await craneState(page)).coins_used).toBe(0);
  expect(errors).toEqual([]);
});
