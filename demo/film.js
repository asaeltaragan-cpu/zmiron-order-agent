// מצלם את הסרטון מול שרת במצב הדגמה, ומוציא גם תסריט לקריינות.
// APP_ENV=demo ... uvicorn app.main:create_app --factory --port 8020
// node demo/film.js http://localhost:8020 out/        (צריך Playwright ו-ffmpeg)
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const scenes = require("./scenes");

const [url, out] = [process.argv[2], path.resolve(process.argv[3])];
const STYLE = `
  #app { height: calc(100vh - 76px) !important; }
  body { padding-bottom: 260px; } #app { margin-bottom: -260px; }
  #film-cap { position: fixed; inset: auto 0 0 0; height: 76px; z-index: 50; background: #0e2a22; color: #fff; display: grid; place-items: center; font-size: 25px; font-weight: 600; }
  #film-card { position: fixed; inset: 0; z-index: 60; background: #0e2a22; color: #fff; display: grid; align-content: center; justify-items: center; gap: 26px; text-align: center; padding: 0 150px; }
  #film-card h2 { font-size: 46px; margin: 0; line-height: 1.25; } #film-card p { font-size: 27px; margin: 0; line-height: 1.6; color: #cfe5dc; }
  #film-ring { position: fixed; z-index: 40; border: 3px solid #d9822b; border-radius: 12px; transition: all .45s ease; pointer-events: none; }
  #film-dot { position: fixed; z-index: 45; width: 26px; height: 26px; margin: -13px; border-radius: 50%; background: #d9822bcc; transition: all .6s ease; pointer-events: none; }`;

const paint = (page, state) => page.evaluate(({ card, cap, box, dot }) => {
  const get = (id) => document.getElementById(id) || Object.assign(document.body.appendChild(document.createElement("div")), { id });
  get("film-cap").textContent = cap || "";
  const c = get("film-card");
  c.style.display = card ? "" : "none";
  if (card) { const h = document.createElement("h2"), p = document.createElement("p"); h.textContent = card.title; p.textContent = card.text; c.replaceChildren(h, p); }
  const ring = get("film-ring");
  ring.style.display = box ? "" : "none";
  if (box) Object.assign(ring.style, { left: `${box.x - 7}px`, top: `${box.y - 7}px`, width: `${box.width + 8}px`, height: `${box.height + 8}px` });
  if (dot) Object.assign(get("film-dot").style, { left: `${dot.x}px`, top: `${dot.y}px` });
}, state);

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

(async () => {
  fs.rmSync(path.join(out, "frames"), { recursive: true, force: true });
  fs.mkdirSync(path.join(out, "frames"), { recursive: true });
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1.5, bypassCSP: true });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(url);
  await page.fill("#login-name", "יעל");
  await page.click("#login button");
  await page.click("#reset");
  await page.waitForTimeout(1500);
  for (let i = 0; i < 3; i++) { await page.click("#demo"); await page.waitForTimeout(1500); }
  await page.waitForFunction(() => document.querySelectorAll(".item").length === 40);
  await page.addStyleTag({ content: STYLE });
  await paint(page, { card: scenes[0].card, dot: { x: 640, y: 740 } });

  const cdp = await context.newCDPSession(page);
  const frames = [];
  cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
    const file = path.join(out, "frames", `${String(frames.length).padStart(5, "0")}.jpg`);
    fs.writeFileSync(file, Buffer.from(data, "base64"));
    frames.push({ file, at: metadata.timestamp });
    cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1920, maxHeight: 1080 });
  await page.waitForTimeout(300);
  const started = Date.now();
  const rows = [];
  let planned = 0;
  for (const s of scenes) {
    rows.push(`| ${clock(planned)} | ${s.seconds} שניות | ${s.say} |`);
    planned += s.seconds;
    if (s.go) { await page.goto(url + s.go); await page.waitForSelector(".risk"); await page.addStyleTag({ content: STYLE }); }
    const target = s.click || s.fill?.[0];
    if (target) {
      const where = page.locator(target).first();
      await where.scrollIntoViewIfNeeded();
      const b = await where.boundingBox();
      await paint(page, { cap: s.cap, dot: { x: b.x + b.width / 2, y: b.y + b.height / 2 } });
      await page.waitForTimeout(800);
      if (s.fill) { await where.fill(s.fill[1]); await where.press("Tab"); } else await where.click();
      await page.waitForTimeout(500);
    }
    let box = null;
    if (s.look) {
      const look = page.locator(s.look).first();
      await look.waitFor();
      if (s.go || s.center) await look.evaluate((el, center) => el.scrollIntoView({ block: center ? "center" : "start" }), Boolean(s.center));
      else await look.scrollIntoViewIfNeeded();
      box = await look.boundingBox();
      box.height = Math.min(box.height, 632 - box.y);
    }
    await paint(page, { card: s.card, cap: s.cap, box });
    await page.waitForTimeout(Math.max(0, started + planned * 1000 - Date.now()));
  }
  await cdp.send("Page.stopScreencast");
  await browser.close();

  const end = frames[0].at + 0.3 + planned;
  const list = frames.map((f, i) => `file '${f.file}'\nduration ${Math.max(0.001, (frames[i + 1]?.at ?? end) - f.at).toFixed(3)}`);
  fs.writeFileSync(path.join(out, "list.txt"), `${list.join("\n")}\nfile '${frames.at(-1).file}'\n`);
  fs.writeFileSync(path.join(out, "narration.md"), `| מתי | אורך | מה אומרים |\n| --- | --- | --- |\n${rows.join("\n")}\n`);
  execFileSync("ffmpeg", ["-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", path.join(out, "list.txt"), "-vf", "scale=1920:1080,fps=25,format=yuv420p",
    "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-movflags", "+faststart", path.join(out, "zmiron-demo.mp4")]);
  fs.rmSync(path.join(out, "frames"), { recursive: true });
  console.log(`${frames.length} frames, ${clock(planned)}`);
})().catch((error) => { console.error(error); process.exit(1); });
