"use strict";
const root = document.getElementById("report");
const el = (tag, className, ...children) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
};
const shekels = new Intl.NumberFormat("he-IL", { style: "currency", currency: "ILS", maximumFractionDigits: 0 });

function customer(c) {
  return el("section", "risk",
    el("div", "risk-top", el("h3", "", `${c.name}, ${c.city}`), el("strong", "", `כ-${shekels.format(c.lost)} בחודש`)),
    ...c.reasons.map((r) => el("p", "", r.text)),
    el("p", "opener", `"${c.opener}"`));
}

(async () => {
  try {
    const response = await fetch("/api/churn");
    if (response.status === 401) { location.href = "/"; return; }
    if (!response.ok) throw new Error();
    const { today, agents } = await response.json();
    const day = new Date(`${today}T12:00`).toLocaleDateString("he-IL", { day: "numeric", month: "long" });
    root.replaceChildren(
      el("p", "", `נכון ל-${day}. הסכום הוא מה שהלקוח קנה בחודש רגיל ולא קונה עכשיו. כל סוכן מקבל ביום ראשון רק את הלקוחות שלו.`),
      ...agents.flatMap((a) => [el("h2", "", a.agent),
        ...(a.customers.length ? a.customers.map(customer) : [el("p", "empty", "אין השבוע לקוחות שמזמינים פחות מהרגיל.")])]));
  } catch {
    root.replaceChildren(el("p", "error", "הדוח לא נטען. לרענן את הדף בעוד רגע."));
  }
})();
