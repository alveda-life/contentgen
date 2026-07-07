// Раздел «Сценарии»: выбор персонажа → тема/тренды → генерация → банк сценариев.
import { api } from "../api.js";
import { notify } from "../app.js";

const el = (html) => {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
};
const esc = (s) =>
  (s || "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

const STATUSES = [
  ["draft", "Черновик"],
  ["approved", "Одобрен"],
  ["shot", "Снят"],
  ["published", "Опубликован"],
];
const LENGTHS = ["15-20 сек", "30-45 сек", "до 60 сек"];

export async function renderScripts(root) {
  let characters = [];
  try {
    characters = await api.characters.list();
  } catch (e) {
    root.innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`;
    return;
  }
  if (!characters.length) {
    root.innerHTML = `<div class="page-head"><div><h1>Сценарии</h1></div></div>
      <div class="empty">Сначала создай персонажа в разделе «Персонажи» —<br>сценарии генерируются от его лица.</div>`;
    return;
  }

  root.innerHTML = `
    <div class="page-head">
      <div><h1>Сценарии</h1><p>Выбери персонажа, задай тему (или найди тренды) — и получи готовые сценарии</p></div>
    </div>
    <div class="gen-panel">
      <div class="gen-row">
        <select id="char" title="Персонаж">
          ${characters.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}
        </select>
        <input id="topic" placeholder="Тема ролика — или нажми «Найти тренды»">
        <select id="count" title="Сколько сценариев">
          ${[1, 2, 3, 4, 5].map((n) => `<option value="${n}"${n === 3 ? " selected" : ""}>${n} шт</option>`).join("")}
        </select>
        <select id="length" title="Длина">
          ${LENGTHS.map((l, i) => `<option${i === 1 ? " selected" : ""}>${l}</option>`).join("")}
        </select>
        <button class="btn ghost" id="trends-btn">📈 Найти тренды</button>
        <button class="btn" id="gen-btn">✨ Сгенерировать</button>
      </div>
      <div id="trends" class="trends"></div>
    </div>
    <div id="generated"></div>
    <h2 class="section-title">Банк сценариев</h2>
    <div id="saved"></div>`;

  const charSel = root.querySelector("#char");
  const topicIn = root.querySelector("#topic");
  const genArea = root.querySelector("#generated");
  const trendsArea = root.querySelector("#trends");

  const loadSaved = async () => {
    const box = root.querySelector("#saved");
    box.innerHTML = `<div class="hint">Загрузка…</div>`;
    try {
      const items = await api.scripts.list(+charSel.value);
      box.innerHTML = "";
      if (!items.length) { box.innerHTML = `<div class="hint">Пока нет сохранённых сценариев для этого персонажа.</div>`; return; }
      items.forEach((s) => box.appendChild(scriptCard(s, true, loadSaved)));
    } catch (e) { box.innerHTML = `<div class="empty">Ошибка: ${esc(e.message)}</div>`; }
  };

  charSel.onchange = () => { genArea.innerHTML = ""; trendsArea.innerHTML = ""; loadSaved(); };

  // Найти тренды
  root.querySelector("#trends-btn").onclick = async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    trendsArea.innerHTML = `<span class="hint"><span class="spinner"></span> Ищу трендовые темы…</span>`;
    try {
      const { topics, _warning } = await api.scripts.trends(+charSel.value);
      if (_warning) notify(_warning, "err");
      trendsArea.innerHTML = "";
      (topics || []).forEach((t) => {
        const chip = el(`<button class="chip" title="${esc(t.angle || "")}">${esc(t.topic)}</button>`);
        chip.onclick = () => { topicIn.value = t.topic; topicIn.focus(); };
        trendsArea.appendChild(chip);
      });
    } catch (err) { trendsArea.innerHTML = `<span class="hint">Ошибка: ${esc(err.message)}</span>`; }
    btn.disabled = false;
  };

  // Сгенерировать
  root.querySelector("#gen-btn").onclick = async (e) => {
    const topic = topicIn.value.trim();
    if (!topic) { notify("Укажи тему или выбери из трендов", "err"); return; }
    const btn = e.currentTarget;
    btn.disabled = true;
    genArea.innerHTML = `<div class="hint" style="padding:20px 0"><span class="spinner"></span> Генерирую сценарии от лица персонажа…</div>`;
    try {
      const res = await api.scripts.generate({
        character_id: +charSel.value,
        topic,
        count: +root.querySelector("#count").value,
        length: root.querySelector("#length").value,
      });
      if (res._warning) notify(res._warning, "err");
      genArea.innerHTML = "";
      const head = el(`<h2 class="section-title">Сгенерировано (не сохранено)</h2>`);
      genArea.appendChild(head);
      (res.scripts || []).forEach((s) => {
        s.topic = topic;
        s.character_id = +charSel.value;
        genArea.appendChild(scriptCard(s, false, loadSaved, genArea));
      });
    } catch (err) { genArea.innerHTML = `<div class="empty">Ошибка: ${esc(err.message)}</div>`; }
    btn.disabled = false;
  };

  loadSaved();
}

// ---------- Карточка сценария (для сгенерированных и сохранённых) ----------
function scriptCard(s, saved, reload, genArea) {
  const tags = Array.isArray(s.hashtags) ? s.hashtags.join(" ") : (s.hashtags || "");
  const field = (key, label, mono = false, copy = false) => `
    <div class="sf">
      <label>${label}${copy ? ` <button class="copy-btn" data-copy="${key}">📋 Копировать</button>` : ""}</label>
      <div class="val ${mono ? "mono" : ""}" contenteditable="true" data-key="${key}">${esc(s[key] || "")}</div>
    </div>`;

  const card = el(`<div class="script-card">
      <div class="script-head">
        <div class="val title" contenteditable="true" data-key="title">${esc(s.title || "Без названия")}</div>
        ${saved ? `<select class="status" data-status>${STATUSES.map(([v, l]) => `<option value="${v}"${s.status === v ? " selected" : ""}>${l}</option>`).join("")}</select>` : ""}
      </div>
      ${field("hook", "🎣 Хук (первые 2 сек)")}
      ${field("body", "🎬 Сценарий")}
      ${field("cta", "📣 Призыв")}
      ${field("visual_idea", "🖼️ Идея кадра")}
      ${field("grok_prompt", "🎥 Промпт для Grok", true, true)}
      ${field("caption", "📝 Подпись к посту", false, true)}
      <div class="sf"><label>#️⃣ Хэштеги</label><div class="val" contenteditable="true" data-key="hashtags">${esc(tags)}</div></div>
      <div class="actions"></div>
    </div>`);

  // копирование
  card.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.onclick = (e) => {
      e.preventDefault();
      const v = card.querySelector(`[data-key="${btn.dataset.copy}"]`).innerText;
      navigator.clipboard.writeText(v).then(() => notify("Скопировано", "ok"), () => notify("Не удалось", "err"));
    };
  });

  const collect = () => {
    const o = { character_id: s.character_id, topic: s.topic || "" };
    card.querySelectorAll("[data-key]").forEach((n) => (o[n.dataset.key] = n.innerText.trim()));
    o.hashtags = (o.hashtags || "").split(/[\s,]+/).filter(Boolean);
    const st = card.querySelector("[data-status]");
    if (st) o.status = st.value;
    return o;
  };

  const actions = card.querySelector(".actions");
  if (saved) {
    const save = el(`<button class="btn">💾 Сохранить</button>`);
    save.onclick = async () => {
      try { await api.scripts.update(s.id, collect()); notify("Сохранено", "ok"); }
      catch (e) { notify("Ошибка: " + e.message, "err"); }
    };
    const del = el(`<button class="btn danger">Удалить</button>`);
    del.onclick = async () => {
      if (!confirm("Удалить сценарий?")) return;
      await api.scripts.delete(s.id);
      reload();
    };
    const st = card.querySelector("[data-status]");
    st.onchange = () => api.scripts.update(s.id, { status: st.value });
    actions.append(save, del);
  } else {
    const save = el(`<button class="btn">💾 Сохранить в банк</button>`);
    save.onclick = async () => {
      try {
        await api.scripts.create(collect());
        notify("Сохранено в банк", "ok");
        save.disabled = true; save.textContent = "✓ В банке";
        reload();
      } catch (e) { notify("Ошибка: " + e.message, "err"); }
    };
    actions.append(save);
  }
  return card;
}
