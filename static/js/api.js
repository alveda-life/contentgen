// API-клиент — все HTTP-вызовы к Flask-бэкенду.
async function request(method, path, body) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try { const j = await res.json(); msg = j.error || msg; } catch {}
    throw new Error(msg);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res;
}

export const api = {
  characters: {
    list: () => request("GET", "/api/characters"),
    get: (id) => request("GET", `/api/characters/${id}`),
    create: (data) => request("POST", "/api/characters", data),
    update: (id, data) => request("PUT", `/api/characters/${id}`, data),
    delete: (id) => request("DELETE", `/api/characters/${id}`),
    compile: (transcript) =>
      request("POST", "/api/characters/compile", { transcript }),
    uploadPhoto: async (id, file) => {
      const fd = new FormData();
      fd.append("photo", file);
      const res = await fetch(`/api/characters/${id}/photo`, { method: "POST", body: fd });
      if (!res.ok) {
        let msg = `HTTP ${res.status}`;
        try { msg = (await res.json()).error || msg; } catch {}
        throw new Error(msg);
      }
      return res.json();
    },
    deletePhoto: (id, path) =>
      request("DELETE", `/api/characters/${id}/photo`, { path }),
  },
  scripts: {
    list: (characterId) =>
      request("GET", `/api/scripts${characterId ? `?character_id=${characterId}` : ""}`),
    create: (data) => request("POST", "/api/scripts", data),
    update: (id, data) => request("PUT", `/api/scripts/${id}`, data),
    delete: (id) => request("DELETE", `/api/scripts/${id}`),
    generate: (data) => request("POST", "/api/scripts/generate", data),
    trends: (characterId) => request("POST", "/api/scripts/trends", { character_id: characterId }),
  },
  videos: {
    list: () => request("GET", "/api/videos"),
    get: (id) => request("GET", `/api/videos/${id}`),
    create: (data) => request("POST", "/api/videos", data),
    update: (id, data) => request("PUT", `/api/videos/${id}`, data),
    delete: (id) => request("DELETE", `/api/videos/${id}`),
    assemble: (id) => request("POST", `/api/videos/${id}/assemble`),
    deleteClip: (id, cid) => request("DELETE", `/api/videos/${id}/clips/${cid}`),
    uploadClip: async (id, file) => {
      const fd = new FormData();
      fd.append("clip", file);
      const res = await fetch(`/api/videos/${id}/clips`, { method: "POST", body: fd });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
      return res.json();
    },
  },
  music: {
    list: () => request("GET", "/api/music"),
    delete: (id) => request("DELETE", `/api/music/${id}`),
    upload: async (file) => {
      const fd = new FormData();
      fd.append("track", file);
      const res = await fetch("/api/music", { method: "POST", body: fd });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
      return res.json();
    },
  },
  status: () => request("GET", "/api/settings/status"),
};
