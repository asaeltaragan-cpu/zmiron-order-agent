// עובר על ההדגמה הציבורית כמו בודק: כניסה בשם בלבד, אישור הזמנה, איפוס ודוח הנטישה.
// node tests/demo.js https://...
const assert = require("node:assert");
const { chromium } = require("playwright");

(async () => {
  const url = process.argv[2];
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 800 } });
  page.setDefaultTimeout(20000);
  await page.goto(url);
  await page.waitForSelector("#login-demo:visible");
  await page.fill("#login-name", "בדיקה אוטומטית");
  await page.click("#login button");
  await page.click("#reset");
  await page.waitForFunction(() => document.querySelectorAll(".item").length === 10);
  await page.locator(".item", { hasText: "מוכן לאישור" }).first().click();
  await page.click("#approve");
  await page.waitForFunction(() => document.querySelector("#toast").textContent.includes("SO-DEMO-"));
  assert(!(await page.isVisible("#voice")));
  await page.screenshot({ path: "demo.png" });
  await page.click("#reset");
  await page.waitForFunction(() => document.querySelectorAll(".item").length === 10);
  await page.goto(url + "/churn");
  await page.waitForSelector(".risk");
  await browser.close();
  console.log("DEMO OK");
})().catch((error) => { console.error(error); process.exit(1); });
