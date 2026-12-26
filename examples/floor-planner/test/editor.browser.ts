import { expect, test } from "@playwright/test";

test("a person plans a small flat by hand", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto("/");
  await expect(page.getByText("all met")).toBeVisible();
  await page.getByRole("button", { name: "New" }).click();

  const plan = page.locator("svg.plan");
  /** Where a point of the plan, in cm, is on the screen. */
  const point = (x: number, y: number) => plan.evaluate((el, [px, py]) => {
    const p = new DOMPoint(px, py).matrixTransform((el as unknown as SVGSVGElement).getScreenCTM()!);
    return { x: p.x, y: p.y };
  }, [x, y] as [number, number]);
  const drag = async (x1: number, y1: number, x2: number, y2: number) => {
    const a = await point(x1, y1), b = await point(x2, y2);
    await page.mouse.move(a.x, a.y); await page.mouse.down(); await page.mouse.move(b.x, b.y, { steps: 5 }); await page.mouse.up();
  };
  const click = async (x: number, y: number) => { const p = await point(x, y); await page.mouse.click(p.x, p.y); };
  const tool = (name: string) => page.getByRole("toolbar").getByRole("button", { name, exact: true }).click();

  await tool("hall"); await drag(0, 0, 200, 400);
  await tool("bed"); await drag(200, 0, 560, 400);
  await expect(page.getByText(/cannot be reached|has no window|No door/).first()).toBeVisible();
  await tool("door"); await click(100, 397);
  await tool("door"); await click(197, 300);
  await tool("window"); await click(556, 200);
  await expect(page.getByText("all met")).toBeVisible();
  await expect(page.getByText("22.4 of 80 m² used")).toBeVisible();

  await page.getByLabel("furniture").or(page.getByLabel("Click a room")).selectOption("double_bed");
  await click(380, 20);
  await expect(page.getByText("all met")).toBeVisible();

  await page.getByRole("button", { name: "r2", exact: true }).click();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText(/is not on a wall between/)).toBeVisible();
  await page.keyboard.press("Control+z");
  await expect(page.getByText("all met")).toBeVisible();

  const [saved] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Save" }).click()]);
  expect(saved.suggestedFilename()).toBe("new-design.nook");
  const [picture] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Picture" }).click()]);
  expect(picture.suggestedFilename()).toBe("new-design.png");
  await page.reload();
  await expect(page.getByText("22.4 of 80 m² used")).toBeVisible();
  expect(errors).toEqual([]);
});

test("the editor fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Rooms" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
