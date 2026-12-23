"use strict";
const $ = (s, r = document) => r.querySelector(s);
const csrf = $('meta[name=csrf]')?.content;

// Theo giao diện sáng/tối của Home Assistant (Ingress cùng nguồn gốc với trang cha).
try {
  const c = getComputedStyle(parent.document.documentElement).getPropertyValue("--primary-background-color").trim();
  if (parent !== window && c) {
    const p = document.createElement("i");
    p.style.color = c; document.body.append(p);
    const [r, g, b] = getComputedStyle(p).color.match(/[\d.]+/g).map(Number);
    p.remove();
    document.documentElement.dataset.theme = r * .299 + g * .587 + b * .114 < 128 ? "dark" : "light";
  }
} catch { /* không đọc được thì dùng prefers-color-scheme */ }

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 4000);
}
async function post(url, data) {
  try {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-CSRF": csrf}, body: JSON.stringify(data)});
    const j = await r.json(); toast(j.message); return r.ok;
  } catch { toast("Không gửi được, thử tải lại trang"); return false; }
}
document.querySelectorAll("[data-cmd]").forEach(b => b.addEventListener("click", async () => {
  if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
  b.disabled = true;
  if (await post("api/command", {action: b.dataset.cmd})) setTimeout(() => location.reload(), 900); else b.disabled = false;
}));
document.querySelectorAll("form[data-config]").forEach(f => f.addEventListener("submit", ev => {
  ev.preventDefault();
  const values = {};
  for (const i of f.elements) if (i.name) values[i.name] = i.type === "checkbox" ? i.checked : i.value;
  post("api/config", {scope: f.dataset.config, values});
}));

// Thanh trượt chế độ: trượt ngay khi ấn, bị từ chối thì trượt về chỗ cũ kèm lý do.
const mode = $("#mode");
if (mode) {
  const note = $("#mode-message"), sides = [...mode.querySelectorAll("button")];
  const slide = to => { mode.dataset.mode = to; sides.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === to))); };
  sides.forEach(b => b.addEventListener("click", async () => {
    const from = mode.dataset.mode, to = b.dataset.mode;
    if (to === from) return;
    if (to === "paid" && !confirm("Chế độ Có phí gọi API tính tiền ở mỗi lần chạy, kể cả lần chạy theo lịch. Chuyển sang Có phí?")) return;
    slide(to); sides.forEach(x => { x.disabled = true; });
    try {
      const r = await fetch("api/config", {method: "POST", headers: {"Content-Type": "application/json", "X-CSRF": csrf}, body: JSON.stringify({scope: "mode", values: {mode: to}})});
      note.textContent = (await r.json()).message;
      if (r.ok) return setTimeout(() => location.reload(), 900);
    } catch { note.textContent = "Không đổi được chế độ, thử lại."; }
    setTimeout(() => { slide(from); sides.forEach(x => { x.disabled = false; }); }, 350);
  }));
}

const live = $("#live");
if (live) {
  const was = live.dataset.active;
  setInterval(async () => {
    try {
      const a = (await (await fetch("api/status")).json()).latest_attempt;
      const active = ["idle", "passed", "failed", "aborted"].includes(a.status) ? "0" : "1";
      if (active !== was) return location.reload();
      if (active === "1") {
        $("#bar").value = a.progress; $("#pct").textContent = a.progress + "%";
        $("#detail").textContent = a.detail || ""; $(".badge", live).textContent = a.status_text;
      }
    } catch { /* mất kết nối tạm thời, lần sau thử lại */ }
  }, 5000);
}

document.addEventListener("click", async ev => {
  const c = ev.target.closest(".cite"), box = ev.target.closest("[data-run]");
  if (!c || !box || ev.ctrlKey || ev.metaKey) return;
  ev.preventDefault();
  const r = await fetch(`api/source/${box.dataset.run}/${c.dataset.source}`).catch(() => null);
  if (!r?.ok) return window.open(c.href, "_blank", "noopener");
  const s = await r.json(), d = $("#dlg"), el = (t, x) => Object.assign(document.createElement(t), {textContent: x});
  const link = Object.assign(el("a", "Mở trang nguồn"), {href: c.href, target: "_blank", rel: "noopener noreferrer", className: "btn"});
  const ul = document.createElement("ul"); s.claims.forEach(x => ul.append(el("li", x)));
  const close = el("button", "Đóng"); close.className = "ghost"; close.onclick = () => d.close();
  const act = el("div", ""); act.className = "actions"; act.append(link, close);
  const kind = {official: "Chính thức", primary: "Nguồn gốc", secondary: "Thứ cấp"}[s.source_type];
  d.replaceChildren(el("h2", `${s.id}. ${s.title}`), el("p", `${s.publisher}. ${kind}. Công bố: ${s.published_at || "không rõ"}. Truy cập: ${s.accessed}`), ul, act);
  d.showModal();
});

const heads = [...document.querySelectorAll(".report h1")];
document.querySelectorAll("[data-jump]").forEach(b => b.addEventListener("click", () => {
  const n = +b.dataset.jump;
  if (!n) return scrollTo({top: 0});
  const i = heads.findLastIndex(h => h.getBoundingClientRect().top < 90);
  heads[Math.max(0, Math.min(heads.length - 1, i + n))]?.scrollIntoView();
}));
if (innerWidth <= 820) $(".toc details")?.removeAttribute("open");
