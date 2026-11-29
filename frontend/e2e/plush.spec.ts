import { expect, test, type Page } from "@playwright/test";

type CraneState = {
  stage: string;
  phase: string;
  prize_kinds: Record<string, string>;
  bodies: { id: string; pos: number[] }[];
  coins_used: number;
};

const craneState = (page: Page) =>
  page.evaluate(() => (window as unknown as { __craneState?: CraneState }).__craneState!);

test("plush stage: drop plush in at a random spot and at a clicked spot", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 30_000 });

  await page.locator(".settings summary").click();
  await page.locator("#stage").selectOption("plush");
  await expect.poll(async () => (await craneState(page)).stage, { timeout: 30_000 }).toBe("plush");
  await expect.poll(async () => Object.keys((await craneState(page)).prize_kinds).length).toBe(4);

  // random spot
  await page.locator("#stock-kind").selectOption("bunny");
  await page.locator("#stock-random").click();
  await expect.poll(async () => Object.keys((await craneState(page)).prize_kinds).length).toBe(5);
  await expect(page.locator("#stock-info")).toContainText("5 prizes");

  // pick a spot: from the top view, click the middle of the play field
  await page.locator('.views button[data-view="top"]').click();
  await page.locator("#stock-kind").selectOption("bear");
  await page.locator("#stock-pick").click();
  await expect(page.locator("#stock-pick")).toHaveText("Click in the view…");
  const box = (await page.locator("#viewport canvas").boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect.poll(async () => Object.keys((await craneState(page)).prize_kinds).length).toBe(6);
  // it was placed under the clicked point (where it then rolls is up to the physics)
  const added = await page.evaluate(() =>
    (window as unknown as { __craneEvents: { event: string; kind?: string; pos?: number[] }[] }).__craneEvents
      .filter((e) => e.event === "prize_added" && e.kind === "bear")
      .pop(),
  );
  expect(Math.abs(added!.pos![0])).toBeLessThan(0.03);
  expect(Math.abs(added!.pos![1])).toBeLessThan(0.05);

  await page.waitForTimeout(1500);
  await page.locator('.views button[data-view="front"]').click();
  await page.waitForTimeout(800);
  await page.locator("#viewport canvas").screenshot({ path: "test-results/20_plush.png" });
  expect((await craneState(page)).coins_used).toBe(0); // stocking is not a play
  expect(errors).toEqual([]);
});
