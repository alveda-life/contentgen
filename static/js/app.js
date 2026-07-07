// SPA-точка входа: роутер + служебные утилиты.
import { renderCharacters } from "./pages/characters.js";
import { renderScripts } from "./pages/scripts.js";
import { renderVideos } from "./pages/videos.js";
import { api } from "./api.js";

const view = document.getElementById("view");

const PAGES = {
  characters: renderCharacters,
  scripts: renderScripts,
  videos: renderVideos,
};

function navigate() {
  const hash = (location.hash || "#/characters").replace("#/", "").split("?")[0];
  const page = PAGES[hash] ? hash : "characters";
  document.querySelectorAll(".sidebar-nav a").forEach((a) =>
    a.classList.toggle("active", a.dataset.page === page)
  );
  view.innerHTML = "";
  PAGES[page](view);
}

window.addEventListener("hashchange", navigate);
window.addEventListener("DOMContentLoaded", async () => {
  if (!location.hash) location.hash = "#/characters";
  navigate();
  // Индикатор доступности Claude
  try {
    const s = await api.status();
    const el = document.getElementById("claude-status");
    el.textContent = s.claude ? `Claude: ${s.model}` : "Claude: нет ключа";
    el.classList.add(s.claude ? "ok" : "off");
  } catch {}
});

// Тост-уведомления (глобально)
export function notify(msg, type = "") {
  const box = document.getElementById("toast");
  const el = document.createElement("div");
  el.className = "t " + type;
  el.innerHTML = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}
window.notify = notify;
