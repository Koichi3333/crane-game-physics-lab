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

test("plush stage: a heap, dropping plush in at random and clicked spots, piling them up", async ({ page }) => {
  // 13-16 plush (3.2 MB GLB) in software WebGL on a 2 vCPU host take longer than the default 240 s
  test.setTimeout(480_000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.locator("#coin")).toBeEnabled({ timeout: 30_000 });

  await page.locator(".settings summary").click();
  await page.locator("#stage").selectOption("plush");
  await expect.poll(async () => (await craneState(page)).stage, { timeout: 30_000 }).toBe("plush");
  // the stage starts as a heap of 13 plush (D20)
  const count = async () => Object.keys((await craneState(page)).prize_kinds).length;
  // each drop-in rebuilds the MuJoCo model; with 13+ plush and software WebGL that can take several seconds
  const added = { timeout: 20_000 };
  await expect.poll(count).toBe(13);
  expect(Object.values((await craneState(page)).prize_kinds)).toContain("panda");

  // random spot
  await page.locator("#stock-kind").selectOption("panda");
  await page.locator("#stock-random").click();
  await expect.poll(count, added).toBe(14);
  await expect(page.locator("#stock-info")).toContainText("14 prizes");

  // pick a spot: from the top view, click the middle of the play field
  await page.locator('.views button[data-view="top"]').click();
  await page.locator("#stock-kind").selectOption("bear");
  await page.locator("#stock-pick").click();
  await expect(page.locator("#stock-pick")).toHaveText("Done picking");
  const box = (await page.locator("#viewport canvas").boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect.poll(count, added).toBe(15);
  type Added = { event: string; id?: string; kind?: string; pos?: number[] };
  const lastAdded = () =>
    page.evaluate(() =>
      (window as unknown as { __craneEvents: Added[] }).__craneEvents.filter((e) => e.event === "prize_added").pop(),
    );
  // it was placed under the clicked point (where it then rolls is up to the physics)
  const first = (await lastAdded())!;
  expect(first.kind).toBe("bear");
  expect(Math.abs(first.pos![0])).toBeLessThan(0.03);
  expect(Math.abs(first.pos![1])).toBeLessThan(0.05);

  // picking stays on: clicking the same spot again drops the next plush on top of the first
  await page.waitForTimeout(1500);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect.poll(count, added).toBe(16);
  const second = (await lastAdded())!;
  expect(second.pos![2]).toBeGreaterThan(first.pos![2] + 0.05);
  await page.locator("#stock-pick").click();
  await expect(page.locator("#stock-pick")).toHaveText("Pick a spot");

  await page.waitForTimeout(1500);
  await page.locator('.views button[data-view="front"]').click();
  await page.waitForTimeout(800);
  await page.locator("#viewport canvas").screenshot({ path: "test-results/20_plush.png" });
  expect((await craneState(page)).coins_used).toBe(0); // stocking is not a play
  expect(errors).toEqual([]);
});
