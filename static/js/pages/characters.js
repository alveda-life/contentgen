// Раздел «Персонажи»: список + интервью-конструктор + карточка персонажа.
import { api } from "../api.js";
import { INTERVIEW } from "../interview.js";
import { notify } from "../app.js";

const el = (html) => {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
};
const esc = (s) =>
  (s || "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

// ---------- Список персонажей ----------
export async function renderCharacters(root) {
  root.innerHTML = `<div class="page-head">
      <div><h1>Персонажи</h1><p>Создавай и храни персонажей для контента</p></div>
      <button class="btn" id="new-char">+ Новый персонаж</button>
    </div><div id="list" class="grid"></div>`;
  root.querySelector("#new-char").onclick = () => startInterview(root);

  const list = root.querySelector("#list");
  try {
    const items = await api.characters.list();
    if (!items.length) {
      list.outerHTML = `<div class="empty">Пока нет персонажей.<br>Нажми «Новый персонаж» и пройди интервью.</div>`;
      return;
    }
    items.forEach((c) => {
      const thumb = c.photos && c.photos.length
        ? `<img class="thumb" src="${c.photos[0]}" loading="lazy">` : "";
      const card = el(`<div class="card">
        ${thumb}
        <h3>${esc(c.name)}</h3>
        <div class="meta">${esc((c.bible && c.bible.summary) || "Черновик")}</div>
      </div>`);
      card.onclick = () => showBible(root, c);
      list.appendChild(card);
    });
  } catch (e) {
    list.innerHTML = `<div class="empty">Ошибка загрузки: ${esc(e.message)}</div>`;
  }
}

// ---------- Интервью ----------
function startInterview(root, existing = null) {
  let step = 0;
  const answers = existing ? [...existing.transcript] : INTERVIEW.map((x) => ({ q: x.q, a: "" }));

  function draw() {
    const item = INTERVIEW[step];
    const pct = Math.round((step / INTERVIEW.length) * 100);
    root.innerHTML = `
      <div class="wizard">
        <div class="progress"><i style="width:${pct}%"></i></div>
        <div class="progress-label">Вопрос ${step + 1} из ${INTERVIEW.length}</div>
        <span class="block-tag">${esc(item.block)}</span>
        <div class="q">${esc(item.q)}${item.optional ? " <span style='color:var(--text3);font-size:13px'>(необязательно)</span>" : ""}</div>
        <div class="hint">${esc(item.hint)}</div>
        <textarea id="ans" placeholder="Опиши своими словами…">${esc(answers[step].a)}</textarea>
        <div class="wizard-nav">
          <button class="btn ghost" id="prev" ${step === 0 ? "disabled" : ""}>← Назад</button>
          <div class="right">
            <button class="btn ghost" id="cancel">Выйти</button>
            <button class="btn" id="next">${step === INTERVIEW.length - 1 ? "Собрать карточку →" : "Далее →"}</button>
          </div>
        </div>
      </div>`;
    const ta = root.querySelector("#ans");
    ta.focus();
    const store = () => { answers[step].a = ta.value.trim(); };
    root.querySelector("#prev").onclick = () => { store(); step--; draw(); };
    root.querySelector("#cancel").onclick = () => { if (confirm("Выйти без сохранения?")) renderCharacters(root); };
    root.querySelector("#next").onclick = () => {
      store();
      if (!answers[step].a && !INTERVIEW[step].optional) {
        notify("Этот вопрос лучше не пропускать", "err");
        return;
      }
      if (step === INTERVIEW.length - 1) return compile(root, answers, existing);
      step++;
      draw();
    };
    // Ctrl+Enter → далее
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) root.querySelector("#next").click();
    });
  }
  draw();
}

// ---------- Компиляция карточки ----------
async function compile(root, answers, existing) {
  root.innerHTML = `<div class="wizard" style="text-align:center;padding-top:80px">
    <div class="q"><span class="spinner"></span> Собираю карточку персонажа…</div>
    <div class="hint">Claude анализирует ответы и достраивает образ.</div></div>`;
  try {
    const bible = await api.characters.compile(answers);
    if (bible._warning) notify(bible._warning, "err");
    showBible(root, { id: existing ? existing.id : null, name: bible.name, transcript: answers, bible }, true);
  } catch (e) {
    notify("Ошибка сборки: " + e.message, "err");
    startInterview(root, { transcript: answers });
  }
}

// ---------- Карточка персонажа (просмотр/редактирование) ----------
const FIELDS = [
  ["summary", "Кратко"],
  ["identity", "Личность / кто это"],
  ["personality", "Характер и ценности"],
  ["voice", "Голос: тон, манера, фразы"],
  ["niche", "Ниша, аудитория, цель"],
  ["boundaries", "Границы и дисклеймеры"],
  ["visual", "Визуальный образ"],
  ["grok_visual_block", "🎥 Промпт-блок для Grok"],
  ["scriptwriter_system", "✍️ Системный промпт для сценариста"],
];

function showBible(root, char, isNew = false) {
  const b = char.bible || {};
  root.innerHTML = `
    <div class="page-head">
      <div><h1>${esc(b.name || char.name)}</h1><p>Карточка персонажа${isNew ? " · черновик" : ""}</p></div>
      <button class="btn ghost" id="back">← К списку</button>
    </div>
    <div class="bible" id="bible"></div>`;
  root.querySelector("#back").onclick = () => renderCharacters(root);

  const wrap = root.querySelector("#bible");
  FIELDS.forEach(([key, label]) => {
    const mono = key === "grok_visual_block" || key === "scriptwriter_system";
    const f = el(`<div class="bible-field">
        <label>${label}${mono ? ` <button class="copy-btn" data-copy="${key}">📋 Копировать</button>` : ""}</label>
        <div class="val ${mono ? "mono" : ""}" contenteditable="true" data-key="${key}">${esc(b[key] || "")}</div>
      </div>`);
    wrap.appendChild(f);
  });

  // Копирование готовых промптов для переиспользования (Grok / сценарист)
  wrap.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.onclick = (e) => {
      e.preventDefault();
      const val = wrap.querySelector(`[data-key="${btn.dataset.copy}"]`).innerText;
      navigator.clipboard.writeText(val).then(
        () => notify("Скопировано в буфер", "ok"),
        () => notify("Не удалось скопировать", "err")
      );
    };
  });

  const actions = el(`<div class="actions">
      <button class="btn" id="save">💾 Сохранить</button>
      <button class="btn ghost" id="dup">📄 Дублировать</button>
      <button class="btn ghost" id="edit">✏️ Изменить ответы</button>
      ${char.id ? '<button class="btn danger" id="del">Удалить</button>' : ""}
    </div>`);
  wrap.prepend(actions);

  const collect = () => {
    const bible = { ...b };
    wrap.querySelectorAll("[data-key]").forEach((n) => (bible[n.dataset.key] = n.innerText.trim()));
    bible.name = char.name;
    return bible;
  };

  // Фото можно загрузить только к сохранённому персонажу — при надобности сохраняем на лету
  async function ensureSaved() {
    if (char.id) {
      await api.characters.update(char.id, { name: char.name, transcript: char.transcript, bible: collect() });
      return char.id;
    }
    const created = await api.characters.create({ name: char.name, transcript: char.transcript, bible: collect() });
    char.id = created.id;
    return char.id;
  }

  // ── Блок фото персонажа (референсы из Grok) ──
  char.photos = char.photos || [];
  const photosBox = el(`<div class="photos-section">
      <label class="photos-label">📸 Фото персонажа из Grok — эталон для консистентности видео</label>
      <div class="photos" id="photos"></div>
    </div>`);

  function renderPhotos() {
    const box = photosBox.querySelector("#photos");
    box.innerHTML = "";
    char.photos.forEach((p) => {
      const t = el(`<div class="photo"><img src="${p}" loading="lazy"><button class="photo-del" title="Удалить">✕</button></div>`);
      t.querySelector("img").onclick = () => window.open(p, "_blank");
      t.querySelector(".photo-del").onclick = async () => {
        try {
          const updated = await api.characters.deletePhoto(char.id, p);
          char.photos = updated.photos || [];
          renderPhotos();
        } catch (e) { notify("Ошибка: " + e.message, "err"); }
      };
      box.appendChild(t);
    });
    const add = el(`<label class="photo add">＋ Загрузить<input type="file" accept="image/*" hidden multiple></label>`);
    add.querySelector("input").onchange = async (ev) => {
      const files = [...ev.target.files];
      if (!files.length) return;
      try {
        const id = await ensureSaved();
        for (const f of files) {
          const updated = await api.characters.uploadPhoto(id, f);
          char.photos = updated.photos || [];
        }
        renderPhotos();
        notify("Фото загружено", "ok");
      } catch (e) { notify("Ошибка загрузки: " + e.message, "err"); }
    };
    box.appendChild(add);
  }
  actions.after(photosBox);
  renderPhotos();

  root.querySelector("#save").onclick = async () => {
    const bible = collect();
    try {
      if (char.id) {
        await api.characters.update(char.id, { name: bible.name, transcript: char.transcript, bible });
      } else {
        const created = await api.characters.create({ name: bible.name, transcript: char.transcript, bible });
        char.id = created.id;
      }
      notify("Сохранено", "ok");
    } catch (e) { notify("Ошибка: " + e.message, "err"); }
  };
  root.querySelector("#dup").onclick = () => {
    const bible = collect();
    bible.name = (char.name || "Персонаж") + " (копия)";
    showBible(root, { id: null, name: bible.name, transcript: [...(char.transcript || [])], bible }, true);
    notify("Копия создана — отредактируй и нажми «Сохранить»", "ok");
  };
  root.querySelector("#edit").onclick = () => startInterview(root, char);
  const del = root.querySelector("#del");
  if (del) del.onclick = async () => {
    if (!confirm("Удалить персонажа?")) return;
    await api.characters.delete(char.id);
    renderCharacters(root);
  };
}
