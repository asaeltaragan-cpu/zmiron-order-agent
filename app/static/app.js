"use strict";
const $ = (id) => document.getElementById(id);
const state = { drafts: [], tab: "open", id: null, picking: null, catalog: [], customers: [], processing: 0 };
const INTENTS = { question: "שאלה", cancel: "ביטול", change: "שינוי הזמנה", other: "לא הזמנה" };
const OPEN = ["waiting", "manual", "sending"];
const money = new Intl.NumberFormat("he-IL", { style: "currency", currency: "ILS" });

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "data") Object.assign(node.dataset, value);
    else if (key.startsWith("aria") || key === "role") node.setAttribute(key.replace("aria", "aria-").toLowerCase(), value);
    else node[key] = value;
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 6000);
}

async function api(method, path, body) {
  let response;
  try {
    response = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  } catch {
    throw new Error("אין חיבור לשרת. מה שהוקלד עדיין על המסך, נסו שוב בעוד רגע.");
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") showLogin();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "אחד השדות לא תקין. כמות היא מספר שלם בין 1 ל-9999.");
    error.status = response.status;
    throw error;
  }
  return data;
}

// כל השינויים נשלחים בזה אחר זה, כדי שאישור מיד אחרי תיקון כמות תמיד יכלול את התיקון
let chain = Promise.resolve();
function save(method, path, makeBody) {
  chain = chain.then(async () => {
    try {
      const fresh = await api(method, path, makeBody());
      state.drafts = state.drafts.map((d) => (d.id === fresh.id ? fresh : d));
      render();
      return fresh;
    } catch (error) {
      toast(error.message);
      if (error.status === 409 || error.status === 422) await load();
      return null;
    }
  });
  return chain;
}

const current = () => state.drafts.find((d) => d.id === state.id);
const isOpen = (d) => OPEN.includes(d.status);
const inTab = (d) => (state.tab === "open" ? isOpen(d) : d.status === state.tab);

function sendLines(id, edit) {
  return save("PUT", `/api/drafts/${id}`, () => {
    const draft = state.drafts.find((d) => d.id === id);
    const lines = draft.lines.map(({ id: line, sku, qty, confirmed }) => ({ id: line, sku, qty, confirmed }));
    return { version: draft.version, lines: edit(lines) };
  });
}
const setLine = (id, line, fields) => sendLines(id, (all) => all.map((l) => (l.id === line ? { ...l, ...fields } : l)));

function tagFor(d) {
  if (d.status === "approved") return el("span", { className: "tag" }, d.priority_order);
  if (d.status === "closed") return el("span", { className: "tag other" }, "טופל ידנית");
  if (d.status === "manual") return el("span", { className: "tag manual" }, "להקליד ידנית");
  if (d.intent !== "order") return el("span", { className: "tag other" }, INTENTS[d.intent]);
  if (!d.customer_id) return el("span", { className: "tag check" }, "לקוח לא מזוהה");
  const open = d.lines.filter((l) => !l.sku || !l.qty || (l.check && !l.confirmed)).length;
  if (open) return el("span", { className: "tag check" }, open === 1 ? "שורה אחת לבדיקה" : `${open} שורות לבדיקה`);
  return el("span", { className: "tag" }, d.blockers.length ? "לא הושלם" : "מוכן לאישור");
}

function renderQueue() {
  const names = { open: "לטיפול", approved: "נשלחו ל-Priority", closed: "טופלו ידנית" };
  for (const tab of document.querySelectorAll("nav button")) {
    const key = tab.dataset.tab;
    const count = state.drafts.filter((d) => (key === "open" ? isOpen(d) : d.status === key)).length;
    tab.textContent = `${names[key]} (${count})`;
    tab.setAttribute("aria-selected", key === state.tab);
  }
  const items = state.drafts.filter(inTab).map((d) =>
    el("button", { className: "item", ariaCurrent: d.id === state.id, onclick: () => { state.id = d.id; state.picking = null; render(); } },
      el("span", { className: "top" }, el("strong", {}, d.customer || "מספר לא מוכר"), el("span", { className: "time" }, d.sent_at.slice(11, 16))),
      el("div", { className: "text", dir: "auto" }, d.text || (d.media ? "הקלטה" : "הודעה בלי טקסט")),
      tagFor(d)));
  if (state.processing) items.unshift(el("p", { className: "empty" }, `קורא ${state.processing} הודעות חדשות...`));
  if (!items.length) items.push(el("p", { className: "empty" }, state.tab === "open" ? "אין הזמנות שמחכות. הודעה חדשה תופיע כאן לבד." : "עדיין אין כאן הזמנות."));
  $("queue").replaceChildren(...items);
}

function picker(d, lineId) {
  const results = el("div");
  const search = el("input", { type: "search", placeholder: "שם מוצר, כינוי או מק\"ט", ariaLabel: "חיפוש מוצר" });
  const show = () => {
    const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const found = !words.length ? [] : state.catalog.filter((p) => {
      const all = `${p.sku} ${p.name} ${p.aliases.join(" ")}`.toLowerCase();
      return words.every((w) => all.includes(w));
    }).slice(0, 8);
    results.replaceChildren(...found.map((p) => el("button", {
      className: "result", onclick: () => {
        state.picking = null;
        if (lineId === "new") sendLines(d.id, (all) => [...all, { id: null, sku: p.sku, qty: null, confirmed: false }]);
        else setLine(d.id, lineId, { sku: p.sku });
      },
    }, p.name, el("small", {}, `${p.unit} · ${p.sku}`))));
    if (words.length && !found.length) results.append(el("p", { className: "empty" }, "לא נמצא מוצר כזה בקטלוג."));
  };
  search.oninput = show;
  search.onkeydown = (e) => {
    if (e.key === "Enter") results.querySelector("button")?.click();
    if (e.key === "Escape") { state.picking = null; render(); }
  };
  return el("div", { className: "picker" }, search, results);
}

function renderLine(d, l) {
  const editable = isOpen(d);
  const waiting = editable && ((l.check && !l.confirmed) || !l.sku || !l.qty);
  const said = l.raw ? (l.source === "usual" ? "מתוך ההזמנה הרגילה" : `נכתב: "${l.raw}"`) : "נוסף ידנית";
  const box = el("div", { className: waiting ? "line check" : "line", data: { line: l.id } });
  box.append(el("div", { className: "row" },
    el("button", { className: "product", disabled: !editable, title: "להחליף מוצר", onclick: () => { state.picking = l.id; render(); } },
      l.name || "לבחור מוצר", el("small", { dir: "auto" }, said)),
    el("input", { type: "number", min: 1, max: 9999, value: l.qty ?? "", disabled: !editable, ariaLabel: `כמות ${l.name || ""}`,
      onchange: (e) => setLine(d.id, l.id, { qty: e.target.value === "" ? null : Number(e.target.value) }) }),
    el("span", { className: "unit" }, l.unit || ""),
    el("span", { className: "price" }, l.price && l.qty ? money.format(l.price * l.qty) : ""),
    editable ? el("button", { className: "remove", ariaLabel: `למחוק ${l.name || "שורה"}`, onclick: () => sendLines(d.id, (all) => all.filter((x) => x.id !== l.id)) }, "×") : null));
  if (waiting && l.why) {
    const options = l.alternatives.map((a) => el("button", { onclick: () => setLine(d.id, l.id, { sku: a.sku }) }, a.name));
    box.append(el("div", { className: "reason" }, el("span", {}, l.why),
      l.sku && l.qty ? el("button", { className: "yes", onclick: () => setLine(d.id, l.id, { confirmed: true }) }, "נכון, להשאיר") : null,
      ...options));
  }
  if (state.picking === l.id && editable) box.append(picker(d, l.id));
  return box;
}

function renderDetail() {
  const d = current();
  $("actions").hidden = !d || !isOpen(d);
  if (!d) {
    $("content").replaceChildren(el("p", { className: "empty" }, "לבחור הזמנה מהרשימה."));
    return;
  }
  const editable = isOpen(d);
  const parts = [
    el("h2", {}, d.customer || "מספר לא מוכר"),
    el("span", { className: "time" }, [d.city, d.phone, d.sent_at.slice(11, 16)].filter(Boolean).join(" · ")),
    el("div", { className: "bubble", dir: "auto" }, d.type === "audio" ? el("small", {}, d.text ? "הקלטה, תומללה אוטומטית" : "הקלטה שלא תומללה") : null,
      d.text || (d.media ? "להקשיב ולהקליד ידנית" : "הודעה בלי טקסט"),
      d.media ? el("audio", { controls: true, preload: "none", src: `/api/drafts/${d.id}/audio` }) : null),
  ];
  if (d.status === "approved") parts.push(el("div", { className: "done" }, `נשלחה ל-Priority, מספר ${d.priority_order}. אישור: ${d.approved_by}, ${d.approved_at.slice(11, 16)}.`));
  if (d.error && editable) parts.push(el("div", { className: "notice bad" }, d.error));
  if (d.intent !== "order" && editable) parts.push(el("div", { className: "notice" }, `ההודעה נראית כמו ${INTENTS[d.intent]} ולא כמו הזמנה חדשה.`));
  if (d.note) parts.push(el("div", { className: "notice" }, `לשים לב: ${d.note}`));
  if (!d.customer_id && editable) {
    const select = el("select", { id: "customer" }, el("option", { value: "" }, "לבחור לקוח"),
      ...state.customers.map((c) => el("option", { value: c.customer_id }, `${c.name}, ${c.city}`)));
    select.onchange = () => select.value && save("PUT", `/api/drafts/${d.id}/customer`, () => ({ version: current().version, customer_id: select.value }));
    parts.push(el("div", { className: "customer" }, el("label", { htmlFor: "customer" }, "המספר לא מופיע אצל אף לקוח."), select));
  }
  parts.push(el("div", { className: "lines" }, ...d.lines.map((l) => renderLine(d, l))));
  if (editable) {
    parts.push(state.picking === "new" ? picker(d, "new") : el("button", { className: "quiet", onclick: () => { state.picking = "new"; render(); } }, "+ להוסיף מוצר"));
  }
  if (d.lines.length) parts.push(el("div", { className: "total" }, el("span", {}, d.lines.length === 1 ? "שורה אחת" : `${d.lines.length} שורות`), el("span", {}, `סה"כ לפי מחירון: ${money.format(d.total)}`)));
  $("content").replaceChildren(...parts);
  $("content").querySelector(".picker input")?.focus();
  $("approve").disabled = d.blockers.length > 0;
  $("approve").hidden = d.intent !== "order" && !d.lines.length;
  $("close").textContent = d.intent === "order" ? "לא הזמנה, לטפל ידנית" : "טופל ידנית";
  $("blockers").textContent = $("approve").hidden ? "" : d.blockers.length ? `לפני אישור: ${d.blockers.join(", ")}.` : "הכול מוכן. לבדוק מול ההודעה ולאשר.";
}

function render() {
  const focus = document.activeElement?.closest?.("[data-line]")?.dataset.line;
  const wasQty = document.activeElement?.type === "number";
  renderQueue();
  renderDetail();
  if (focus && wasQty) document.querySelector(`[data-line="${focus}"] input[type=number]`)?.focus();
}

function next() {
  state.id = state.drafts.find((d) => inTab(d))?.id ?? null;
  state.picking = null;
  render();
}

async function load() {
  const data = await api("GET", "/api/drafts");
  state.drafts = data.drafts;
  state.processing = data.processing;
  if (!current()) state.id = state.drafts.find(inTab)?.id ?? null;
}

async function poll() {
  const typing = document.activeElement?.matches?.("#content input, #content select");
  const playing = [...document.querySelectorAll("audio")].some((a) => !a.paused);
  if (!$("app").hidden && !typing && !playing && state.picking === null) {
    await chain;
    try { await load(); render(); } catch { /* הניסיון הבא בעוד רגע */ }
  }
  setTimeout(poll, state.processing ? 1000 : 4000);
}

function showLogin() { $("app").hidden = true; $("login").hidden = false; }

async function start() {
  try {
    const info = await api("GET", "/api/start");
    Object.assign(state, { catalog: info.catalog, customers: info.customers });
    $("who").textContent = info.name;
    $("demo").hidden = !info.demo;
    $("demo").disabled = false;
    $("voice").hidden = !info.upload;
    $("reset").hidden = !info.reset;
    $("voice-note").textContent = info.transcriber === "whisper"
      ? "ההקלטה מתומללת על המחשב הזה ולא נשלחת לשום ספק."
      : "במצב ההדגמה מתומללות רק הקלטות הדוגמה. הקלטה חדשה תעבור להקלדה ידנית. לתמלול אמיתי: TRANSCRIBER=whisper, לפי ה-README.";
    $("voice-customer").replaceChildren(el("option", { value: "" }, "מספר לא מוכר"),
      ...info.customers.map((c) => el("option", { value: c.customer_id }, `${c.name}, ${c.city}`)));
    const engines = {
      offline: "מצב הדגמה בלי מודל: ההודעות מפוענחות במנוע כללים פשוט, שמזהה פחות מ-Claude.",
      recorded: "מצב הדגמה: תשובות אמיתיות של Claude, שהוקלטו ב-30.12.2026 על הודעות הדוגמה.",
    };
    $("engine").hidden = !engines[info.extractor];
    $("engine").textContent = engines[info.extractor] || "";
    $("login").hidden = true;
    $("app").hidden = false;
    await load();
    render();
  } catch (error) {
    if (error.status !== 401) toast(error.message);
  }
}

$("login").onsubmit = async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try {
    await api("POST", "/api/login", { name: $("login-name").value, password: $("login-password").value });
    $("login-password").value = "";
    await start();
  } catch (error) { $("login-error").textContent = error.message; }
};
$("voice").onclick = () => { $("voice-error").textContent = ""; $("voice-box").showModal(); };
$("voice-send").onclick = async () => {
  const file = $("voice-file").files[0];
  if (!file) { $("voice-error").textContent = "לבחור קובץ קול."; return; }
  const byName = { ogg: "audio/ogg", opus: "audio/ogg", m4a: "audio/mp4", mp3: "audio/mpeg", wav: "audio/wav", aac: "audio/aac" };
  const type = file.type.startsWith("audio/") ? file.type : byName[file.name.split(".").pop().toLowerCase()] || "application/octet-stream";
  $("voice-send").disabled = true;
  try {
    const response = await fetch(`/api/demo/audio?customer_id=${encodeURIComponent($("voice-customer").value)}`, { method: "POST", headers: { "Content-Type": type }, body: file });
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || "ההעלאה נכשלה, נסו שוב.");
    $("voice-file").value = "";
    $("voice-box").close();
    toast("ההקלטה התקבלה. היא תופיע ברשימה אחרי התמלול.");
    state.processing = 1;
  } catch (error) { $("voice-error").textContent = error instanceof TypeError ? "אין חיבור לשרת. הקובץ עדיין נבחר, נסו שוב." : error.message; }
  $("voice-send").disabled = false;
};
$("logout").onclick = async () => { await api("POST", "/api/logout").catch(() => {}); showLogin(); };
$("demo").onclick = async () => {
  try {
    const { left } = await api("POST", "/api/demo/messages?count=10");
    $("demo").disabled = left === 0;
    state.processing = 1;
    setTimeout(async () => { await load(); render(); }, 700);
  } catch (error) { toast(error.message); }
};
$("reset").onclick = async () => {
  try {
    await chain;
    await api("POST", "/api/demo/reset");
    Object.assign(state, { id: null, picking: null, tab: "open", processing: 1 });
    $("demo").disabled = false;
    setTimeout(async () => { await load(); next(); }, 700);
  } catch (error) { toast(error.message); }
};
for (const tab of document.querySelectorAll("nav button")) tab.onclick = () => { state.tab = tab.dataset.tab; next(); };
$("approve").onclick = async () => {
  const id = state.id;
  $("approve").disabled = true;
  const fresh = await save("POST", `/api/drafts/${id}/approve`, () => ({ version: state.drafts.find((d) => d.id === id).version }));
  if (fresh?.status === "approved") { toast(`נשלחה ל-Priority: ${fresh.customer}, ${fresh.priority_order}`); next(); } else render();
};
$("close").onclick = async () => {
  const id = state.id;
  const fresh = await save("POST", `/api/drafts/${id}/close`, () => ({ version: state.drafts.find((d) => d.id === id).version }));
  if (fresh) next();
};
api("GET", "/mode").then(({ demo }) => {
  if (!demo) return;
  $("login-secret").hidden = true;
  $("login-password").required = false;
  $("login-demo").hidden = false;
}).catch(() => {});
start();
poll();
