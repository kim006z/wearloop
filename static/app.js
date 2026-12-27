const $ = (sel) => document.querySelector(sel);

const won = (n) => "₩" + Number(n || 0).toLocaleString("en-US");

let state = { items: [], looks: [], photo: null, summary: {} };
let localPhotoPreview = null;
let garmentFile = null;
const lookStarted = {};

function toast(message) {
  let el = document.querySelector(".toast");
  if (!el) {
    el = document.createElement("div");
    el.className = "toast";
    document.body.appendChild(el);
  }
  el.textContent = message;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2600);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function fmtDuration(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

function elapsedFor(look) {
  const started = lookStarted[look.id] || (look.started_at ? Date.parse(look.started_at) : Date.now());
  lookStarted[look.id] = started;
  return fmtDuration(Date.now() - started);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  let body = {};
  try {
    body = await res.json();
  } catch (e) {
    body = {};
  }
  if (!res.ok) {
    throw new Error(body.message || body.error || `Request failed (${res.status})`);
  }
  return body;
}

const following = new Set();

async function refresh() {
  state = await api("/api/state");
  renderPhoto();
  renderItems();
  renderLooks();
  // If the page was reloaded while a try-on is still rendering, keep following it.
  for (const look of state.looks || []) {
    if (look.status === "processing" && !following.has(look.id)) {
      following.add(look.id);
      followLook(look.id);
    }
  }
}

function renderPhoto() {
  const box = $("#photo-state");
  const text = $("#dropzone-text");
  const meta = $("#photo-meta");
  if (state.photo) {
    box.classList.add("ready");
    if (localPhotoPreview) {
      box.innerHTML = `<div><img src="${localPhotoPreview}" alt="Your photo" /><span class="meta">Photo ready</span></div>`;
    } else {
      box.innerHTML = `<div>Photo ready<br><span class="meta">${state.photo.image_id.slice(0, 14)}…</span></div>`;
    }
    text.textContent = "Replace photo";
    meta.textContent = state.photo.expires_at
      ? `Photo id expires ${state.photo.expires_at.replace("T", " ").slice(0, 16)} UTC — refreshed automatically when it expires.`
      : "";
  } else {
    box.classList.remove("ready");
    box.textContent = "No photo yet";
    text.textContent = "Choose a photo or drop it here";
    meta.textContent = "";
  }
}

function renderItems() {
  const list = $("#items");
  const s = state.summary || {};
  $("#summary").innerHTML = `
    <div><b>${s.items || 0}</b> pieces</div>
    <div><b>${s.total_wears || 0}</b> wears logged</div>
    <div><b>${s.average_cost_per_wear ? won(s.average_cost_per_wear) : "—"}</b> average cost per wear</div>
    <div><b>${s.under_used || 0}</b> under ${won(s.target)} per wear</div>`;

  if (!state.items.length) {
    list.innerHTML = `<li class="meta">Nothing here yet. Add the pieces you actually wear.</li>`;
    return;
  }

  list.innerHTML = state.items
    .map((item) => {
      const cpe = item.cost_per_wear == null ? "not worn yet" : won(item.cost_per_wear) + " / wear";
      const togo = item.wears_to_target > 0 ? `${item.wears_to_target} more wears to ${won(s.target)}` : "at target";
      const thumbSrc = item.garment_thumb || item.garment_url || "";
      const thumb = thumbSrc
        ? `<img class="thumb" src="${escapeHtml(thumbSrc)}" alt="${escapeHtml(item.name)}" />`
        : `<span class="thumb empty">no img</span>`;
      return `<li data-id="${item.id}">
        ${thumb}
        <span><span class="name">${escapeHtml(item.name)}</span>
          <span class="meta"> · ${item.category}${item.colour ? " · " + escapeHtml(item.colour) : ""}</span>
          <span class="meta meta-line"> · ${won(item.price)} · ${cpe} · ${togo}</span></span>
        <button data-wear="${item.id}">+1 wear</button>
        <button class="primary" data-look="${item.id}">Try on</button>
      </li>`;
    })
    .join("");
}

function renderLooks() {
  const wrap = $("#looks");
  const looks = state.looks || [];
  if (!looks.length) {
    wrap.innerHTML = `<p class="meta">No looks yet. Press “Try on” on a piece.</p>`;
    return;
  }
  wrap.innerHTML = looks
    .map((look) => {
      if (look.status === "processing") {
        return `<article class="look pending" data-look-id="${look.id}">
          <div class="spinner-wrap"><div><div class="spinner"></div>Rendering on Clothsy AI…<br><b data-timer="${look.id}">${elapsedFor(look)}</b></div></div>
          <div class="body">
            <span class="name">${escapeHtml(look.item_name)}</span>
            <span class="meta">${look.cost_per_wear == null ? "—" : won(look.cost_per_wear) + " / wear"}</span>
            <span class="trace">POST /tryons → 202 · GET /tryons/{id} every 2.5 s</span>
          </div>
        </article>`;
      }
      if (look.status !== "success") {
        return `<article class="look failed" data-look-id="${look.id}">
          <div class="body">
            <span class="name">${escapeHtml(look.item_name)}</span>
            <span class="error">${escapeHtml(look.error_message || look.error || "try-on failed")}</span>
            <span class="trace">${escapeHtml(look.error || "")}</span>
            <div class="row"><button data-refresh="${look.item_id}">Try again</button></div>
          </div>
        </article>`;
      }
      const img = look.result_path
        ? `<div class="media"><img src="${look.result_path}" alt="AI-generated try-on: ${escapeHtml(look.item_name)} on your photo" /><span class="ai-tag">AI try-on</span></div>`
        : "";
      const latency = look.latency_ms != null ? `Rendered in ${fmtDuration(look.latency_ms)}` : "";
      const trace = look.tryon_id
        ? `POST /tryons → 202 · GET /tryons/{id} every 2.5 s · ${String(look.tryon_id).slice(0, 8)}`
        : "";
      return `<article class="look ${look.approved ? "approved" : ""}">
        ${img}
        <div class="body">
          <span class="name">${escapeHtml(look.item_name)}</span>
          <span class="meta">${look.cost_per_wear == null ? "—" : won(look.cost_per_wear) + " / wear"}</span>
          <span class="badge">${latency}</span>
          <span class="trace">${escapeHtml(trace)}</span>
          <div class="row">
            <button data-approve="${look.id}" class="${look.approved ? "" : "primary"}">${look.approved ? "Approved" : "Approve"}</button>
            <button data-refresh="${look.item_id}">Redo</button>
          </div>
        </div>
      </article>`;
    })
    .join("");
}

function escapeHtml(value) {
  return String(value || "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

setInterval(() => {
  document.querySelectorAll("[data-timer]").forEach((el) => {
    const look = (state.looks || []).find((l) => l.id === el.dataset.timer);
    if (look) el.textContent = elapsedFor(look);
  });
}, 1000);

async function uploadPhoto(file) {
  if (!$("#consent").checked) {
    $("#photo-input").value = "";
    toast("Tick the consent box first, then choose your photo again.");
    return;
  }
  const data = new FormData();
  data.append("photo", file);
  try {
    await api("/api/photo", { method: "POST", body: data });
    localPhotoPreview = URL.createObjectURL(file);
    $("#photo-input").value = "";
    toast("Photo ready");
    await refresh();
  } catch (err) {
    $("#photo-input").value = "";
    toast(err.message);
  }
}

$("#photo-input").addEventListener("change", (event) => {
  const file = event.target.files[0];
  if (file) uploadPhoto(file);
});

const dropzone = $("#dropzone");
["dragover", "dragenter"].forEach((type) =>
  dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.add("over");
  })
);
["dragleave", "drop"].forEach((type) =>
  dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.remove("over");
  })
);
dropzone.addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (file) uploadPhoto(file);
});

$("#garment-input").addEventListener("change", (event) => {
  garmentFile = event.target.files[0] || null;
  const label = $("#garment-file-label");
  if (garmentFile) {
    label.textContent = garmentFile.name;
    label.parentElement.classList.add("has-file");
  } else {
    label.textContent = "or upload a photo of the piece";
    label.parentElement.classList.remove("has-file");
  }
});

$("#item-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  try {
    let body;
    if (garmentFile) {
      body = new FormData(form);
      body.set("garment_file", garmentFile);
    } else {
      const payload = Object.fromEntries(new FormData(form).entries());
      body = JSON.stringify(payload);
    }
    await api("/api/items", {
      method: "POST",
      headers: garmentFile ? undefined : { "Content-Type": "application/json" },
      body,
    });
    form.reset();
    garmentFile = null;
    $("#garment-file-label").textContent = "or upload a photo of the piece";
    $("#garment-file-label").parentElement.classList.remove("has-file");
    toast("Added to wardrobe");
    await refresh();
  } catch (err) {
    toast(err.message);
  }
});

$("#check-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.target).entries());
  try {
    const { check } = await api("/api/purchase-check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const v = check.verdict;
    const rows = (check.overlaps || [])
      .map((o) => `<li>${escapeHtml(o.name)} — ${Math.round(o.score * 100)}% (${escapeHtml((o.reasons || []).join(", "))})</li>`)
      .join("");
    $("#verdict").innerHTML = `<div class="card ${v.decision}">
        <h3>${escapeHtml(v.headline)}</h3>
        <div>${escapeHtml(check.candidate.name)} · ${won(check.price)} · ${escapeHtml(check.candidate.category)}</div>
        <p>${escapeHtml(v.detail)}</p>
        ${rows ? `<ul>${rows}</ul>` : ""}
      </div>`;
  } catch (err) {
    toast(err.message);
  }
});

async function startLook(itemId, force = false) {
  const res = await api("/api/looks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ item_id: itemId, force }),
  });
  if (res.cached || res.look.status !== "processing") {
    await refresh();
    return;
  }
  lookStarted[res.look.id] = res.look.started_at ? Date.parse(res.look.started_at) : Date.now();
  await refresh();
}

async function followLook(lookId) {
  following.add(lookId);
  try {
    for (;;) {
      await sleep(2500);
      let body;
      try {
        body = await api(`/api/looks/${lookId}`);
      } catch (err) {
        toast(err.message);
        break;
      }
      const look = body.look;
      if (look.status === "success" || look.status === "failed") {
        if (look.status === "failed") toast(look.error_message || "Try-on failed");
        break;
      }
    }
  } finally {
    following.delete(lookId);
  }
  await refresh();
}

document.addEventListener("click", async (event) => {
  const target = event.target.closest("button");
  if (!target) return;
  try {
    if (target.dataset.look) {
      target.disabled = true;
      target.textContent = "Starting…";
      await startLook(target.dataset.look);
      target.disabled = false;
      target.textContent = "Try on";
    } else if (target.dataset.refresh) {
      target.disabled = true;
      await startLook(target.dataset.refresh, true);
    } else if (target.dataset.approve) {
      await api(`/api/looks/${target.dataset.approve}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved: true }),
      });
      await refresh();
    } else if (target.dataset.wear) {
      await api(`/api/items/${target.dataset.wear}/wear`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ count: 1 }),
      });
      await refresh();
    }
  } catch (err) {
    toast(err.message);
    target.disabled = false;
  }
});

refresh().catch((err) => toast(err.message));
