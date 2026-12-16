// 分帳儀表板（LIFF）。所有使用者輸入的文字都用 textContent 放進畫面，避免 XSS。
const $ = (sel) => document.querySelector(sel);
const SVG = "http://www.w3.org/2000/svg";
const CURRENCIES = ["TWD", "JPY", "USD", "KRW", "EUR", "HKD", "THB", "SGD", "CNY", "GBP", "AUD", "VND"];
const DEMO_USERS = { "demo-xiaoming": "小明", "demo-xiaohua": "小華", "demo-amei": "阿美", "demo-dawei": "大偉" };

const params = new URLSearchParams(location.search);
const token = params.get("t") || "";
let auth = {};        // 要附在 API 請求的 headers
let data = null;      // 最新的帳本摘要

// ---------- 啟動與身分 ----------
async function boot() {
  if (!token) return fail("連結少了帳本代碼，請在群組裡輸入「儀表板」重新打開");
  const config = await (await fetch("/api/config")).json();

  if (config.demo && (token === "demo" || !config.liff_id)) {
    setupDemo();
  } else if (config.liff_id) {
    await loadScript("https://static.line-scdn.net/liff/edge/2/sdk.js");
    await liff.init({ liffId: config.liff_id });
    if (!liff.isLoggedIn()) return liff.login({ redirectUri: location.href });
    auth = { Authorization: `Bearer ${liff.getIDToken()}` };
  } else {
    return fail("儀表板尚未設定 LIFF_ID");
  }
  await refresh();
}

function setupDemo() {
  const select = $("#demo-user");
  for (const [id, name] of Object.entries(DEMO_USERS)) select.add(new Option(name, id));
  select.value = localStorage.getItem("demo-user") || "demo-xiaoming";
  const apply = () => {
    auth = { "X-Demo-User": select.value };
    localStorage.setItem("demo-user", select.value);
  };
  select.addEventListener("change", () => { apply(); refresh(); });
  $("#demo-switch").hidden = false;
  apply();
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = () => reject(new Error("LIFF SDK 載入失敗"));
    document.head.append(s);
  });
}

async function api(path, options = {}) {
  const res = await fetch(`/api/ledgers/${encodeURIComponent(token)}${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...auth, ...(options.headers || {}) },
  });
  if (res.status === 204) return null;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "發生錯誤，請稍後再試");
  return body;
}

async function refresh() {
  try {
    data = await api("");
    render();
  } catch (err) {
    fail(err.message);
  }
}

function fail(message) {
  $("#status").textContent = `😵 ${message}`;
  $("#status").hidden = false;
  $("#content").hidden = true;
  $("#app").setAttribute("aria-busy", "false");
}

// ---------- 格式 ----------
const SYMBOL = { TWD: "$", JPY: "¥", USD: "US$", KRW: "₩", EUR: "€", GBP: "£" };
const ZERO_DEC = new Set(["TWD", "JPY", "KRW", "VND"]);
function money(n, cur) {
  cur = cur || data.base_currency;
  const text = Number(n).toLocaleString("zh-TW", { maximumFractionDigits: ZERO_DEC.has(cur) ? 0 : 2 });
  return SYMBOL[cur] ? `${SYMBOL[cur]}${text}` : `${text} ${cur}`;
}
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};
const svgEl = (tag, attrs = {}) => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};

// ---------- 畫面 ----------
function render() {
  $("#status").hidden = true;
  $("#content").hidden = false;
  $("#app").setAttribute("aria-busy", "false");

  $("#total").textContent = money(data.total);
  $("#count").textContent = `${data.entries.length} 筆 · ${data.members.length} 人`;

  const mine = data.net[data.me] || 0;
  $("#me-label").textContent = `${data.me}（你）`;
  $("#me-net").textContent = mine === 0 ? "打平 🎉" : money(Math.abs(mine));
  $("#me-sub").textContent = mine > 0 ? "別人要給你" : mine < 0 ? "你要給別人" : "不用轉帳";

  renderTransfers();
  renderNetChart();
  renderCategoryChart();
  renderEntries();
}

function renderTransfers() {
  const ul = $("#transfers");
  ul.replaceChildren();
  if (!data.transfers.length) return ul.append(el("li", "empty", "大家打平，不用轉帳 🎉"));
  for (const t of data.transfers) {
    const li = el("li");
    li.append(
      el("span", t.from === data.me ? "me" : "", t.from),
      el("span", "arrow", "→"),
      el("span", t.to === data.me ? "me" : "", t.to),
      el("span", "amt", money(t.amount)),
    );
    ul.append(li);
  }
}

// 圓角只做在資料端，基準線那端保持方角
function barPath(x0, x1, y, h, r = 4) {
  const w = Math.abs(x1 - x0);
  r = Math.min(r, w / 2, h / 2);
  if (w < 0.5) return "";
  if (x1 >= x0) {
    return `M${x0},${y}H${x1 - r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 - r},${y + h}H${x0}Z`;
  }
  return `M${x0},${y}H${x1 + r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 + r},${y + h}H${x0}Z`;
}

function attachTooltip(target, text) {
  const tip = $("#tooltip");
  const show = (e) => {
    tip.textContent = text;
    tip.hidden = false;
    const p = e.touches ? e.touches[0] : e;
    tip.style.left = `${Math.min(p.clientX + 12, innerWidth - tip.offsetWidth - 8)}px`;
    tip.style.top = `${p.clientY - tip.offsetHeight - 10}px`;
  };
  target.addEventListener("pointermove", show);
  target.addEventListener("pointerdown", show);
  target.addEventListener("pointerleave", () => { tip.hidden = true; });
}

function renderNetChart() {
  const box = $("#net-chart");
  box.replaceChildren();
  const rows = Object.entries(data.net).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return box.append(el("p", "empty", "還沒有資料"));

  const W = Math.max(300, box.clientWidth), rowH = 36, barH = 18, labelW = 76, pad = 66;
  const H = rows.length * rowH + 8;
  const max = Math.max(1, ...rows.map(([, v]) => Math.abs(v)));
  const mid = labelW + (W - labelW) / 2;
  const scale = ((W - labelW) / 2 - pad) / max;

  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": "每人收支：" + rows.map(([n, v]) => `${n} ${v >= 0 ? "收" : "付"} ${money(Math.abs(v))}`).join("，") });
  rows.forEach(([name, v], i) => {
    const y = i * rowH + 4;
    const g = svgEl("g", { class: "row" });
    const x1 = mid + v * scale;
    g.append(svgEl("rect", { class: "hit", x: 0, y, width: W, height: rowH }));
    const label = svgEl("text", { x: 0, y: y + rowH / 2 + 5 });
    label.textContent = name === data.me ? `${name}（你）` : name;
    g.append(label);
    if (v !== 0) {
      g.append(svgEl("path", { class: "bar", d: barPath(mid, x1, y + (rowH - barH) / 2, barH),
        fill: v > 0 ? "var(--pos)" : "var(--neg)" }));
    }
    const value = svgEl("text", { x: v >= 0 ? x1 + 6 : x1 - 6, y: y + rowH / 2 + 5,
      "text-anchor": v >= 0 ? "start" : "end" });
    value.textContent = v === 0 ? "±0" : `${v > 0 ? "+" : "−"}${money(Math.abs(v))}`;
    g.append(value);
    attachTooltip(g, `${name}：付了 ${money(data.paid_by[name] || 0)}，應分攤 ${money(data.consumed_by[name] || 0)}`);
    svg.append(g);
  });
  svg.append(svgEl("line", { class: "axis", x1: mid, x2: mid, y1: 0, y2: H }));
  box.append(svg);
}

function renderCategoryChart() {
  const box = $("#cat-chart");
  box.replaceChildren();
  const rows = data.by_category;
  if (!rows.length) return box.append(el("p", "empty", "還沒有資料"));

  const W = Math.max(300, box.clientWidth), rowH = 34, barH = 16, labelW = 70, valueW = 104;
  const H = rows.length * rowH + 4;
  const max = Math.max(...rows.map((r) => r.amount));
  const scale = (W - labelW - valueW) / max;

  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": "花費分類：" + rows.map((r) => `${r.label} ${money(r.amount)}`).join("，") });
  rows.forEach((r, i) => {
    const y = i * rowH + 2;
    const pct = data.total ? Math.round((r.amount / data.total) * 100) : 0;
    const g = svgEl("g", { class: "row" });
    g.append(svgEl("rect", { class: "hit", x: 0, y, width: W, height: rowH }));
    const label = svgEl("text", { x: 0, y: y + rowH / 2 + 5 });
    label.textContent = r.label;
    g.append(label);
    const x1 = labelW + r.amount * scale;
    g.append(svgEl("path", { class: "bar", d: barPath(labelW, x1, y + (rowH - barH) / 2, barH), fill: "var(--seq)" }));
    const value = svgEl("text", { x: x1 + 6, y: y + rowH / 2 + 5 });
    value.textContent = money(r.amount);
    const p = svgEl("tspan", { class: "muted", dx: 6 });
    p.textContent = `${pct}%`;
    value.append(p);
    g.append(value);
    attachTooltip(g, `${r.label}：${money(r.amount)}（${pct}%）`);
    svg.append(g);
  });
  svg.append(svgEl("line", { class: "axis", x1: labelW, x2: labelW, y1: 0, y2: H }));
  box.append(svg);
}

function renderEntries() {
  const ul = $("#entries");
  ul.replaceChildren();
  if (!data.entries.length) return ul.append(el("li", "empty", "還沒有帳目，點右上角記一筆吧"));
  for (const e of data.entries) {
    const li = el("li");
    const people = Object.keys(e.shares);
    li.append(
      el("span", "title", `#${e.seq} ${e.note}`),
      el("span", "money", money(e.amount)),
      el("span", "meta", `${e.payer} 付 · ${people.length} 人分：${people.join("、")}`),
      el("span", "orig", e.original_amount ? money(e.original_amount, e.currency) : ""),
    );
    const del = el("button", "del", "刪除");
    del.type = "button";
    del.setAttribute("aria-label", `刪除第 ${e.seq} 筆 ${e.note}`);
    del.addEventListener("click", async () => {
      if (!confirm(`確定刪除「#${e.seq} ${e.note}」？`)) return;
      try { await api(`/entries/${e.seq}`, { method: "DELETE" }); await refresh(); }
      catch (err) { alert(err.message); }
    });
    li.append(del);
    ul.append(li);
  }
}

// ---------- 記一筆 ----------
const dialog = $("#add-dialog");
const form = $("#add-form");
const weights = new Map();

$("#add-btn").addEventListener("click", () => {
  form.reset();
  $("#form-error").textContent = "";
  const cur = $("#currency");
  cur.replaceChildren(...CURRENCIES.map((c) => new Option(c, c)));
  cur.value = data.default_currency;
  const payer = $("#payer");
  payer.replaceChildren(...data.members.map((m) => new Option(m === data.me ? `${m}（你）` : m, m)));
  payer.value = data.members.includes(data.me) ? data.me : data.members[0];

  const box = $("#participants");
  box.replaceChildren();
  weights.clear();
  for (const m of data.members) {
    weights.set(m, 1);
    const row = el("div", "participant");
    const label = el("label");
    const cb = el("input");
    cb.type = "checkbox"; cb.checked = true; cb.value = m; cb.name = "who";
    label.append(cb, document.createTextNode(m));
    const stepper = el("div", "stepper");
    const out = el("output", "", "×1");
    const minus = el("button", "", "−"); minus.type = "button"; minus.setAttribute("aria-label", `${m} 少一份`);
    const plus = el("button", "", "+"); plus.type = "button"; plus.setAttribute("aria-label", `${m} 多一份`);
    const set = (n) => { weights.set(m, Math.max(1, Math.min(9, n))); out.textContent = `×${weights.get(m)}`; };
    minus.addEventListener("click", () => set(weights.get(m) - 1));
    plus.addEventListener("click", () => set(weights.get(m) + 1));
    stepper.append(minus, out, plus);
    row.append(label, stepper);
    box.append(row);
  }
  dialog.showModal();
});

$("#cancel").addEventListener("click", () => dialog.close());

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const fd = new FormData(form);
  const who = fd.getAll("who");
  if (!who.length) return ($("#form-error").textContent = "至少要選一個人分");
  const payer = fd.get("payer");
  const btn = $("#submit");
  btn.disabled = true;
  try {
    await api("/entries", {
      method: "POST",
      body: JSON.stringify({
        note: fd.get("note"),
        amount: fd.get("amount"),
        currency: fd.get("currency"),
        payer,
        participants: who.map((name) => ({ name, weight: weights.get(name) || 1 })),
        payer_excluded: !who.includes(payer),
      }),
    });
    dialog.close();
    await refresh();
  } catch (err) {
    $("#form-error").textContent = err.message;
  } finally {
    btn.disabled = false;
  }
});

let resizeTimer;
addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => data && (renderNetChart(), renderCategoryChart()), 150);
});

boot().catch((err) => fail(err.message));
