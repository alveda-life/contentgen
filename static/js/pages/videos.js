// Раздел «Сборка видео»: клипы → «Собрать» → субтитры + обработка + музыка + склейка.
import { api } from "../api.js";
import { notify } from "../app.js";

const el = (html) => {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
};
const esc = (s) =>
  (s || "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

const INTENSITY = [["light", "Лёгкая"], ["medium", "Средняя"], ["strong", "Сильная"]];
let pollTimer = null;
const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };

export async function renderVideos(root) {
  stopPoll();
  root.innerHTML = `<div class="page-head">
      <div><h1>Сборка видео</h1><p>Загрузи клипы из Grok → «Собрать»: субтитры, «живая» обработка, музыка, склейка</p></div>
      <button class="btn" id="new">+ Новая сборка</button>
    </div>
    <div id="envnote"></div>
    <div id="list" class="grid"></div>`;
  root.querySelector("#new").onclick = async () => {
    const b = await api.videos.create({ name: "Новая сборка" });
    showBuild(root, b);
  };

  // предупреждение о недостающих инструментах
  try {
    const s = await api.status();
    const note = root.querySelector("#envnote");
    const warns = [];
    if (!s.ffmpeg) warns.push("ffmpeg не найден — обработка не запустится (brew install ffmpeg)");
    if (!s.whisper) warns.push("Whisper не установлен — субтитры будут пропущены (pip install faster-whisper)");
    if (warns.length) note.innerHTML = `<div class="warnbar">⚠ ${warns.map(esc).join("<br>⚠ ")}</div>`;
  } catch {}

  const list = root.querySelector("#list");
  try {
    const items = await api.videos.list();
    if (!items.length) { list.outerHTML = `<div class="empty">Пока нет сборок.<br>Нажми «Новая сборка».</div>`; return; }
    items.forEach((b) => {
      const card = el(`<div class="card">
        <h3>${esc(b.name)}</h3>
        <div class="meta">${b.clips.length} клип(ов) · ${statusLabel(b.status)}</div>
      </div>`);
      card.onclick = () => showBuild(root, b);
      list.appendChild(card);
    });
  } catch (e) { list.innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
}

function statusLabel(s) {
  return { draft: "черновик", processing: "собирается…", done: "готово ✅", error: "ошибка ❌" }[s] || s;
}

async function showBuild(root, build) {
  stopPoll();
  // всегда берём свежую версию
  try { build = await api.videos.get(build.id); } catch {}
  const music = await api.music.list().catch(() => []);

  const processing = build.status === "processing";
  root.innerHTML = `
    <div class="page-head">
      <div><input id="bname" class="title-input" value="${esc(build.name)}"></div>
      <button class="btn ghost" id="back">← К списку</button>
    </div>
    <div class="build">
      <section class="block">
        <h3>1. Клипы из Grok <span class="hint2">по порядку — так и склеятся</span></h3>
        <div id="clips" class="clips"></div>
        <label class="btn ghost" style="margin-top:10px">＋ Добавить клипы
          <input id="clipinput" type="file" accept="video/*" multiple hidden ${processing ? "disabled" : ""}>
        </label>
      </section>

      <section class="block">
        <h3>2. Настройки</h3>
        <div class="opts">
          <label class="opt"><span>Субтитры (речь → EN, подсветка слова)</span>
            <input type="checkbox" id="subs" ${build.subtitles ? "checked" : ""}></label>
          <label class="opt"><span>«Живая» обработка</span>
            <select id="intensity">${INTENSITY.map(([v, l]) => `<option value="${v}"${build.intensity === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
          <label class="opt"><span>Музыка</span>
            <select id="music">
              <option value="">— без музыки —</option>
              ${music.map((m) => `<option value="${m.id}"${build.music_id === m.id ? " selected" : ""}>${esc(m.name)}</option>`).join("")}
            </select></label>
          <label class="btn ghost" style="align-self:start">＋ Загрузить музыку
            <input id="musicinput" type="file" accept="audio/*" hidden></label>
        </div>
      </section>

      <section class="block">
        <h3>3. Сборка</h3>
        <button class="btn" id="assemble" ${processing ? "disabled" : ""}>🎬 Собрать</button>
        <div id="statusbox"></div>
      </section>
    </div>`;

  root.querySelector("#back").onclick = () => renderVideos(root);

  // имя
  const nameIn = root.querySelector("#bname");
  nameIn.onchange = () => api.videos.update(build.id, { name: nameIn.value.trim() || "Сборка" });

  // клипы
  renderClips(root, build);
  root.querySelector("#clipinput").onchange = async (e) => {
    const files = [...e.target.files];
    for (const f of files) {
      try { await api.videos.uploadClip(build.id, f); } catch (err) { notify("Ошибка: " + err.message, "err"); }
    }
    showBuild(root, build);
  };

  // настройки
  root.querySelector("#subs").onchange = (e) => api.videos.update(build.id, { subtitles: e.target.checked });
  root.querySelector("#intensity").onchange = (e) => api.videos.update(build.id, { intensity: e.target.value });
  root.querySelector("#music").onchange = (e) =>
    api.videos.update(build.id, { music_id: e.target.value ? +e.target.value : null });
  root.querySelector("#musicinput").onchange = async (e) => {
    if (!e.target.files[0]) return;
    try { await api.music.upload(e.target.files[0]); notify("Музыка загружена", "ok"); showBuild(root, build); }
    catch (err) { notify("Ошибка: " + err.message, "err"); }
  };

  // сборка
  root.querySelector("#assemble").onclick = async () => {
    try {
      await api.videos.assemble(build.id);
      startPoll(root, build.id);
    } catch (e) { notify("Ошибка: " + e.message, "err"); }
  };

  renderStatus(root, build);
  if (processing) startPoll(root, build.id);
}

function renderClips(root, build) {
  const box = root.querySelector("#clips");
  box.innerHTML = "";
  if (!build.clips.length) { box.innerHTML = `<div class="hint">Клипов пока нет.</div>`; return; }
  build.clips.forEach((c, i) => {
    const row = el(`<div class="clip-row">
      <span class="num">${i + 1}</span>
      <span class="fn">${esc(c.name)}</span>
      <span class="clip-actions">
        <button class="mini" data-up ${i === 0 ? "disabled" : ""}>↑</button>
        <button class="mini" data-down ${i === build.clips.length - 1 ? "disabled" : ""}>↓</button>
        <button class="mini del" data-del>✕</button>
      </span></div>`);
    const move = async (delta) => {
      const order = build.clips.map((x) => x.id);
      const [item] = order.splice(i, 1);
      order.splice(i + delta, 0, item);
      await api.videos.update(build.id, { clip_order: order });
      showBuild(root, build);
    };
    row.querySelector("[data-up]").onclick = () => move(-1);
    row.querySelector("[data-down]").onclick = () => move(1);
    row.querySelector("[data-del]").onclick = async () => {
      await api.videos.deleteClip(build.id, c.id);
      showBuild(root, build);
    };
    box.appendChild(row);
  });
}

function renderStatus(root, build) {
  const box = root.querySelector("#statusbox");
  if (!box) return;
  let html = "";
  if (build.status === "processing")
    html += `<div class="proc"><span class="spinner"></span> ${esc(build.progress || "собираю…")}</div>`;
  else if (build.status === "error")
    html += `<div class="proc err">❌ Ошибка сборки — см. лог</div>`;
  if (build.log && build.log.length)
    html += `<pre class="log">${esc(build.log.join("\n"))}</pre>`;
  if (build.status === "done" && build.output)
    html += `<div class="result">
        <video src="${build.output}" controls playsinline></video>
        <a class="btn" href="${build.output}" download>⬇ Скачать готовое видео</a>
      </div>`;
  box.innerHTML = html;
}

function startPoll(root, id) {
  stopPoll();
  pollTimer = setInterval(async () => {
    let b;
    try { b = await api.videos.get(id); } catch { return; }
    const box = root.querySelector("#statusbox");
    if (!box) { stopPoll(); return; }  // ушли со страницы
    renderStatus(root, b);
    if (b.status !== "processing") {
      stopPoll();
      const btn = root.querySelector("#assemble");
      if (btn) btn.disabled = false;
      if (b.status === "done") notify("Видео собрано ✅", "ok");
    }
  }, 2000);
}
