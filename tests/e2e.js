// בדיקת מסך מקצה לקצה מול שרת מקומי עם DB ריק: node tests/e2e.js <סיסמה>
const { chromium } = require("playwright");
const assert = require("assert");
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1366, height: 800 } });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(process.env.URL || "http://localhost:8000");
  await page.fill("#login-name", "דנה");
  await page.fill("#login-password", "טעות");
  await page.click("#login button");
  await page.waitForFunction(() => document.getElementById("login-error").textContent.includes("לא נכונה"));
  await page.fill("#login-password", process.argv[2]);
  await page.click("#login button");
  await page.waitForSelector("#app:not([hidden])");
  for (let i = 1; i <= 4; i++) {
    await page.click("#demo");
    await page.waitForFunction((n) => document.querySelectorAll(".item").length === n, i * 10, { timeout: 15000 });
  }
  const approve = page.locator("#approve");
  // הזמנה ברורה: אישור בלחיצה אחת
  await page.locator(".item", { hasText: "ותוסיף שני ארגזי טחינה" }).click();
  assert(await approve.isEnabled());
  await approve.click();
  await page.locator("nav button", { hasText: "Priority (1)" }).waitFor();
  // הזמנה עם כמות חסרה: חסומה עד שממלאים, ואישור מיד אחרי ההקלדה כולל אותה
  await page.locator(".item", { hasText: "צריך קמח" }).click();
  assert(await approve.isDisabled());
  await page.fill(".line input", "12");
  await page.press(".line input", "Tab");
  await page.waitForFunction(() => !document.getElementById("approve").disabled);
  await approve.click();
  await page.locator("nav button", { hasText: "Priority (2)" }).waitFor();
  // כמות חריגה דורשת אישור מפורש
  await page.locator(".item", { hasText: "עוד 50 סלמון" }).click();
  assert(await approve.isDisabled());
  await page.fill(".line input", "50");  // Claude השאיר את הכמות ריקה. 50 הוא מעל פי 3 מהשיא של הלקוח
  await page.press(".line input", "Tab");
  await page.click(".reason .yes");
  await page.waitForFunction(() => !document.getElementById("approve").disabled);
  // לקוח לא מוכר
  await page.locator(".item", { hasText: "מספר לא מוכר" }).click();
  assert(await approve.isDisabled());
  await page.selectOption("#customer", { index: 1 });
  await page.waitForFunction(() => !document.getElementById("customer"));
  // הוספת מוצר דרך החיפוש
  await page.click("text=+ להוסיף מוצר");
  await page.fill(".picker input", "לאפה");
  await page.press(".picker input", "Enter");
  await page.waitForFunction(() => document.querySelectorAll(".line").length === 3);
  // שאלה לא נשלחת ל-Priority
  await page.locator(".item", { hasText: "מתי מגיע המשלוח" }).click();
  assert(await approve.isHidden());
  await page.click("#close");
  await page.locator("nav button", { hasText: "ידנית (1)" }).waitFor();
  // דוח לקוחות בסיכון: שלושה לקוחות, אחד לכל סוכן
  await page.click("text=לקוחות בסיכון");
  await page.waitForFunction(() => document.querySelectorAll(".risk").length === 3);
  assert.deepStrictEqual(errors, []);
  await browser.close();
  console.log("E2E OK");
})().catch((e) => { console.error(e); process.exit(1); });
