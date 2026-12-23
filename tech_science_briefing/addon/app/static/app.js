"use strict";
const base = document.body.dataset.base || "";
const live = document.getElementById("live");
const message = document.getElementById("message");

document.querySelectorAll(".time").forEach((el) => {
  const t = new Date(el.textContent);
  if (!Number.isNaN(t.getTime())) el.textContent = t.toLocaleString("vi-VN", { timeZone: "Asia/Bangkok" });
});
document.querySelectorAll("[data-submit]").forEach((el) => el.addEventListener("change", () => el.form.submit()));

document.querySelectorAll("[data-cmd]").forEach((button) => button.addEventListener("click", async () => {
  button.disabled = true;
  try {
    const r = await fetch(`${base}/api/${button.dataset.cmd}`, { method: "POST", headers: { "X-TSB": "1" } });
    message.textContent = (await r.json()).message;
    if (r.ok) setTimeout(() => location.reload(), 1200);
    else button.disabled = false;
  } catch {
    message.textContent = "Không gửi được lệnh, hãy thử lại.";
    button.disabled = false;
  }
}));

async function send(path, body) {
  const r = await fetch(`${base}/api/${path}`, {
    method: "POST", headers: { "X-TSB": "1", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  return { ok: r.ok, data: await r.json() };
}

// Thanh trượt chế độ: trượt ngay khi ấn, bị từ chối thì tự trượt về chỗ cũ kèm lý do.
const mode = document.getElementById("mode");
if (mode) {
  const note = document.getElementById("mode-message");
  const sides = mode.querySelectorAll("button");
  const slide = (to) => {
    mode.dataset.mode = to;
    sides.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === to)));
  };
  sides.forEach((button) => button.addEventListener("click", async () => {
    const from = mode.dataset.mode;
    // Ấn vào bên đang sáng thì không làm gì.
    if (button.dataset.mode === from) return;
    slide(button.dataset.mode);
    sides.forEach((b) => { b.disabled = true; });
    try {
      const { ok, data } = await send(`mode/${button.dataset.mode}`);
      note.textContent = data.message;
      if (ok) { setTimeout(() => location.reload(), 900); return; }
    } catch {
      note.textContent = "Không đổi được chế độ, hãy thử lại.";
    }
    setTimeout(() => { slide(from); sides.forEach((b) => { b.disabled = false; }); }, 350);
  }));
}

const ai = document.getElementById("ai");
if (ai) {
  const note = document.getElementById("ai-message");
  const picks = ai.querySelectorAll("select");
  fetch(`${base}/api/ai`).then(async (r) => {
    const data = await r.json();
    if (!r.ok) { note.textContent = data.message; return; }
    if (!data.entities.length) note.textContent = "Home Assistant chưa có AI Task nào. Bản tin vẫn chạy, chỉ không có phần dịch và tóm tắt.";
    picks.forEach((select, i) => {
      data.entities.forEach(([id, name]) => {
        let o = [...select.options].find((x) => x.value === id);
        if (!o) { o = new Option("", id); select.add(o); }
        o.textContent = `${name} (${id})`;
      });
      select.value = data.chosen[i] || "";
    });
  }).catch(() => { note.textContent = "Không đọc được danh sách AI từ Home Assistant."; });
  picks.forEach((select) => select.addEventListener("change", async () => {
    try {
      note.textContent = (await send("ai", { entities: [...picks].map((x) => x.value) })).data.message;
    } catch {
      note.textContent = "Không lưu được, hãy thử lại.";
    }
  }));
}

// Khi đang chạy, hỏi trạng thái mỗi 5 giây và tải lại trang khi đổi giai đoạn.
if (live && live.dataset.running === "1") {
  const phase = document.getElementById("phase").textContent;
  setInterval(async () => {
    try {
      const s = await (await fetch(`${base}/api/status`)).json();
      if (s.phase !== phase || !s.running) location.reload();
    } catch { /* mất kết nối tạm thời, lần sau thử lại */ }
  }, 5000);
}
