/* PhotoSheet Studio Suite — web UI.
   Flow: upload (multi) -> crop each photo (auto queue) -> background
   remove via /api/remove (1 ClipDrop credit per photo) -> finish
   settings -> Add to Sheet -> A4 preview -> Download PNG/PDF / Print.
*/
"use strict";

const $ = (id) => document.getElementById(id);
const BG_COLORS = ["#2196F3", "#FFFFFF", "#000000", "#FF0000", "#00AA00",
  "#FFFF00", "#808080", "#87CEEB", "#FFC0CB", "#FFA500", "#800080",
  "#000080", "#8B4513"];

let photos = [];          // {id, name, file, origURL, status, cutoutBlob, cutoutURL}
let sheetItems = [];      // photo ids, one entry per copy on the sheet
let sheetBlob = null;
let bgColour = "#2196F3";
let nextId = 1;

function say(msg) { $("statusbar").textContent = msg; }

function cssFilter() {
  const b = +$("brightness").value, c = +$("contrast").value,
        s = +$("saturation").value, sh = +$("sharpness").value;
  return `brightness(${b}) contrast(${c}) saturate(${s})` +
    (sh !== 1 ? ` contrast(${1 + (sh - 1) * 0.15})` : "");
}

/* ---------------------------------------------------------- key status */
async function refreshKeyStatus() {
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    const badge = $("key-badge");
    if (d.key_set) {
      badge.textContent = "API key: set";
      badge.className = "badge ok";
      $("key-banner").style.display = "none";
    } else {
      badge.textContent = "API key: NOT SET";
      badge.className = "badge warn";
      $("key-banner").style.display = "block";
    }
  } catch (e) {
    $("key-badge").textContent = "API key: unknown";
    $("key-badge").className = "badge warn";
  }
}

/* ------------------------------------------------------ background palette */
const paletteEl = $("bg-palette");
BG_COLORS.forEach((c) => {
  const b = document.createElement("button");
  b.className = "swatch" + (c === bgColour ? " selected" : "");
  b.style.background = c;
  b.title = c;
  b.onclick = () => { setBg(c); };
  paletteEl.appendChild(b);
});
function setBg(c) {
  bgColour = c;
  document.querySelectorAll(".swatch").forEach((el) => {
    el.classList.toggle("selected", el.style.background === "" ||
      rgbToHex(el.style.background) === c.toLowerCase());
  });
  $("bg-custom").value = c.startsWith("#") ? c : "#2196F3";
  document.querySelectorAll(".photo-card img").forEach((img) => {
    img.style.background = c === "transparent" ? "#ccc" : c;
  });
}
function rgbToHex(rgb) {
  const m = rgb.match(/\d+/g);
  if (!m) return rgb;
  return "#" + m.slice(0, 3).map((n) => (+n).toString(16).padStart(2, "0")).join("");
}
$("bg-custom").addEventListener("input", (e) => setBg(e.target.value));
$("bg-transparent-btn").onclick = () => setBg("transparent");

/* -------------------------------------------------------------- sliders */
["brightness", "contrast", "saturation", "sharpness", "softening"].forEach((n) => {
  $(n).addEventListener("input", () => {
    $(n + "-val").textContent = (+$(n).value).toFixed(2);
    document.querySelectorAll(".photo-card img").forEach((img) => {
      img.style.filter = cssFilter();
    });
  });
});

/* -------------------------------------------------------------- upload */
$("upload-btn").onclick = () => $("file-input").click();
$("file-input").addEventListener("change", (e) => {
  const files = [...e.target.files];
  if (!files.length) return;
  files.forEach((f) => {
    photos.push({
      id: nextId++, name: f.name, file: f,
      origURL: URL.createObjectURL(f),
      status: "waiting", cutoutBlob: null, cutoutURL: null,
    });
  });
  e.target.value = "";
  renderQueue();
  say(files.length + " photo(s) uploaded — crop editor opening…");
  openNextCropper();
});
$("clear-all-btn").onclick = () => {
  photos.forEach((p) => { URL.revokeObjectURL(p.origURL); if (p.cutoutURL) URL.revokeObjectURL(p.cutoutURL); });
  photos = []; sheetItems = []; sheetBlob = null;
  renderQueue(); updateSheetUI(); $("sheet-frame").innerHTML =
    "<span>Add photos to the sheet to see the A4 preview here.</span>";
  say("All photos cleared.");
};

function renderQueue() {
  const q = $("queue");
  q.innerHTML = "";
  photos.forEach((p) => {
    const card = document.createElement("div");
    card.className = "photo-card" + (p.status === "ready" ? " ready" : "");
    const img = document.createElement("img");
    img.src = p.cutoutURL || p.origURL;
    img.style.background = p.cutoutURL ? (bgColour === "transparent" ? "#ccc" : bgColour) : "#999";
    img.style.filter = cssFilter();
    const name = document.createElement("div");
    name.className = "name"; name.textContent = p.name;
    const st = document.createElement("div");
    st.className = "status";
    st.textContent = p.status === "ready" ? "Ready ✓" :
      p.status === "removing" ? "Removing background…" : "Waiting for crop";
    const btn = document.createElement("button");
    btn.textContent = p.status === "ready" ? "Re-crop" : "Crop";
    btn.onclick = () => openCropper(p);
    card.append(img, name, st, btn);
    q.appendChild(card);
  });
  $("queue-count").textContent = photos.length ? photos.length + " photo(s)" : "";
}

/* --------------------------------------------------------- crop editor */
const canvas = $("crop-canvas");
const ctx = canvas.getContext("2d");
let cropPhoto = null, cropImg = null;
let scale = 1, ox = 0, oy = 0;          // display transform
let rect = null;                        // {x,y,w,h} in IMAGE pixels
let drag = null;                        // {mode, ax, ay, startRect}
const RATIO_W = 6, RATIO_H = 7;         // locked 1.2 x 1.4 inch

function fitCanvas() {
  const r = canvas.parentElement.getBoundingClientRect();
  canvas.width = Math.max(300, Math.floor(r.width));
  canvas.height = Math.max(300, Math.floor(window.innerHeight - 140));
  if (cropImg) drawCrop();
}
window.addEventListener("resize", () => { if ($("crop-modal").classList.contains("open")) fitCanvas(); });

function drawCrop() {
  const cw = canvas.width, ch = canvas.height;
  scale = Math.min(cw / cropImg.width, ch / cropImg.height);
  ox = (cw - cropImg.width * scale) / 2;
  oy = (ch - cropImg.height * scale) / 2;
  ctx.clearRect(0, 0, cw, ch);
  ctx.drawImage(cropImg, ox, oy, cropImg.width * scale, cropImg.height * scale);
  if (!rect) return;
  const x = ox + rect.x * scale, y = oy + rect.y * scale,
        w = rect.w * scale, h = rect.h * scale;
  ctx.fillStyle = "rgba(0,0,0,0.55)";
  ctx.fillRect(0, 0, cw, y); ctx.fillRect(0, y + h, cw, ch - y - h);
  ctx.fillRect(0, y, x, h); ctx.fillRect(x + w, y, cw - x - w, h);
  ctx.strokeStyle = "#00ffb3"; ctx.lineWidth = 2;
  ctx.strokeRect(x, y, w, h);
  ctx.strokeStyle = "rgba(180,221,205,0.9)"; ctx.lineWidth = 1;
  ctx.setLineDash([3, 4]);
  [1 / 3, 2 / 3].forEach((f) => {
    ctx.beginPath(); ctx.moveTo(x + w * f, y); ctx.lineTo(x + w * f, y + h); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x, y + h * f); ctx.lineTo(x + w, y + h * f); ctx.stroke();
  });
  ctx.setLineDash([]);
  [[x, y], [x + w, y], [x, y + h], [x + w, y + h]].forEach(([hx, hy]) => {
    ctx.fillStyle = "#fff"; ctx.strokeStyle = "#00996e";
    ctx.fillRect(hx - 5, hy - 5, 10, 10); ctx.strokeRect(hx - 5, hy - 5, 10, 10);
  });
  $("crop-size-label").textContent =
    `Crop: ${Math.round(rect.w)} x ${Math.round(rect.h)} px  (1.2 x 1.4 inch @ 300 DPI)`;
}

function defaultRect() {
  const w = cropImg.width, h = cropImg.height;
  let bw, bh;
  if (w * RATIO_H <= h * RATIO_W) { bw = w; bh = w * RATIO_H / RATIO_W; }
  else { bh = h; bw = h * RATIO_W / RATIO_H; }
  return { x: (w - bw) / 2, y: (h - bh) / 2, w: bw, h: bh };
}

function openCropper(photo) {
  cropPhoto = photo;
  const img = new Image();
  img.onload = () => {
    cropImg = img;
    rect = defaultRect();
    $("crop-title").textContent =
      `Crop — ${photo.name}` +
      (photos.length > 1 ? `  (Photo ${photos.indexOf(photo) + 1} of ${photos.length})` : "");
    $("crop-modal").classList.add("open");
    fitCanvas();
  };
  img.onerror = () => say("Could not load " + photo.name + " for cropping.");
  img.src = photo.origURL;
}
function openNextCropper() {
  const next = photos.find((p) => p.status === "waiting");
  if (next) openCropper(next);
}
function closeCropper() { $("crop-modal").classList.remove("open"); cropPhoto = null; }

function toImageCoords(e) {
  const r = canvas.getBoundingClientRect();
  return { x: (e.clientX - r.left - ox) / scale, y: (e.clientY - r.top - oy) / scale };
}
function cornerAt(px, py) {
  if (!rect) return null;
  const pts = { nw: [rect.x, rect.y], ne: [rect.x + rect.w, rect.y],
                sw: [rect.x, rect.y + rect.h], se: [rect.x + rect.w, rect.y + rect.h] };
  for (const [k, [cx, cy]] of Object.entries(pts)) {
    if (Math.abs(px - cx) * scale <= 14 && Math.abs(py - cy) * scale <= 14) return k;
  }
  return null;
}
canvas.addEventListener("pointerdown", (e) => {
  if (!cropImg || !rect) return;
  const p = toImageCoords(e);
  const corner = cornerAt(p.x, p.y);
  canvas.setPointerCapture(e.pointerId);
  if (corner) drag = { mode: corner, ax: p.x, ay: p.y, start: { ...rect } };
  else if (p.x >= rect.x && p.x <= rect.x + rect.w && p.y >= rect.y && p.y <= rect.y + rect.h)
    drag = { mode: "move", ax: p.x, ay: p.y, start: { ...rect } };
  else drag = { mode: "draw", ax: p.x, ay: p.y, start: null };
});
canvas.addEventListener("pointermove", (e) => {
  if (!drag || !cropImg) return;
  const p = toImageCoords(e);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  if (drag.mode === "move") {
    const dx = p.x - drag.ax, dy = p.y - drag.ay;
    rect = { ...drag.start,
      x: clamp(drag.start.x + dx, 0, cropImg.width - drag.start.w),
      y: clamp(drag.start.y + dy, 0, cropImg.height - drag.start.h) };
  } else if (drag.mode === "draw") {
    let w = Math.abs(p.x - drag.ax);
    let h = w * RATIO_H / RATIO_W;
    let x = Math.min(p.x, drag.ax), y = Math.min(p.y, drag.ay);
    if (x + w > cropImg.width) { w = cropImg.width - x; h = w * RATIO_H / RATIO_W; }
    if (y + h > cropImg.height) { h = cropImg.height - y; w = h * RATIO_W / RATIO_H; }
    if (w >= 10 && h >= 10) rect = { x, y, w, h };
  } else {  // corner resize, opposite corner fixed, ratio locked
    const s = drag.start;
    let a = { x: s.x, y: s.y }, b = { x: s.x + s.w, y: s.y + s.h };
    if (drag.mode === "nw") a = { x: p.x, y: p.y };
    if (drag.mode === "ne") { b.x = p.x; a.y = p.y; }
    if (drag.mode === "sw") { a.x = p.x; b.y = p.y; }
    if (drag.mode === "se") b = { x: p.x, y: p.y };
    let w = Math.abs(b.x - a.x);
    let h = w * RATIO_H / RATIO_W;
    const x0 = Math.min(a.x, b.x), y0 = Math.min(a.y, b.y);
    const x1 = Math.min(cropImg.width, x0 + w), y1 = Math.min(cropImg.height, y0 + h);
    w = x1 - x0; h = w * RATIO_H / RATIO_W;
    if (w >= 10 && h >= 10 && y0 + h <= cropImg.height) rect = { x: x0, y: y0, w, h };
  }
  drawCrop();
});
canvas.addEventListener("pointerup", () => { drag = null; });

function scaleRect(f) {
  if (!rect) return;
  const cx = rect.x + rect.w / 2, cy = rect.y + rect.h / 2;
  let w = rect.w * f, h = w * RATIO_H / RATIO_W;
  w = Math.max(10, Math.min(cropImg.width, w));
  h = w * RATIO_H / RATIO_W;
  if (h > cropImg.height) { h = cropImg.height; w = h * RATIO_W / RATIO_H; }
  rect = { x: Math.max(0, Math.min(cropImg.width - w, cx - w / 2)),
           y: Math.max(0, Math.min(cropImg.height - h, cy - h / 2)), w, h };
  drawCrop();
}
$("crop-zoom-in").onclick = () => scaleRect(1.04);
$("crop-zoom-out").onclick = () => scaleRect(0.96);
$("crop-reset").onclick = () => { rect = defaultRect(); drawCrop(); };
$("crop-cancel").onclick = () => { closeCropper(); say("Crop cancelled."); };

document.addEventListener("keydown", (e) => {
  if (!$("crop-modal").classList.contains("open") || !rect) return;
  const step = e.shiftKey ? 10 : 1;
  const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0],
                  ArrowUp: [0, -step], ArrowDown: [0, step] };
  if (moves[e.key]) {
    const [dx, dy] = moves[e.key];
    rect.x = Math.max(0, Math.min(cropImg.width - rect.w, rect.x + dx));
    rect.y = Math.max(0, Math.min(cropImg.height - rect.h, rect.y + dy));
    drawCrop(); e.preventDefault();
  } else if (e.key === "+" || e.key === "=") { scaleRect(1.04); e.preventDefault(); }
  else if (e.key === "-") { scaleRect(0.96); e.preventDefault(); }
  else if (e.key === "Enter" && e.ctrlKey) { applyCrop(); e.preventDefault(); }
  else if (e.key === "Escape") { closeCropper(); }
});

async function applyCrop() {
  if (!cropPhoto || !cropImg || !rect) return;
  const photo = cropPhoto;
  const r = { x: Math.round(rect.x), y: Math.round(rect.y),
              w: Math.round(rect.w), h: Math.round(rect.h) };
  const off = document.createElement("canvas");
  off.width = r.w; off.height = r.h;
  off.getContext("2d").drawImage(cropImg, r.x, r.y, r.w, r.h, 0, 0, r.w, r.h);
  const blob = await new Promise((res) => off.toBlob(res, "image/png"));
  photo.status = "removing";
  renderQueue();
  say(`Removing background — ${photo.name}… (1 credit per photo)`);
  const fd = new FormData();
  fd.append("image_file", blob, "photo.png");
  let resp;
  try {
    resp = await fetch("/api/remove", { method: "POST", body: fd });
  } catch (e) {
    photo.status = "waiting";
    renderQueue(); closeCropper();
    say("Could not reach the server. Check your connection and try again.");
    return;
  }
  if (!resp.ok) {
    let msg = "Background removal failed (HTTP " + resp.status + ").";
    try { msg = (await resp.json()).error || msg; } catch (e) { /* keep default */ }
    photo.status = "waiting";
    renderQueue(); closeCropper();
    say(msg);
    alert(msg);
    return;
  }
  const cutout = await resp.blob();
  const remaining = resp.headers.get("X-Remaining-Credits");
  if (remaining !== null) $("credit-badge").textContent = "Credits: " + remaining;
  if (photo.cutoutURL) URL.revokeObjectURL(photo.cutoutURL);
  photo.cutoutBlob = cutout;
  photo.cutoutURL = URL.createObjectURL(cutout);
  photo.status = "ready";
  renderQueue();
  closeCropper();
  say(`Background removed — ${photo.name} is ready.`);
  openNextCropper();  // next photo in the queue opens by itself
}
$("crop-apply").onclick = applyCrop;

/* --------------------------------------------------------------- settings */
function gatherSettings() {
  const size = document.querySelector('input[name="size"]:checked').value;
  const bw = document.querySelector('input[name="border-width"]:checked').value;
  return {
    bg: bgColour,
    border: $("border-on").checked ? "on" : "off",
    border_width: bw,
    border_colour: $("border-colour").value,
    size,
    brightness: $("brightness").value,
    contrast: $("contrast").value,
    saturation: $("saturation").value,
    sharpness: $("sharpness").value,
    softening: $("softening").value,
    copies: Math.max(1, Math.min(42, parseInt($("copies").value || "6", 10))),
  };
}

/* ------------------------------------------------------------------ sheet */
function readyPhotos() { return photos.filter((p) => p.status === "ready"); }

async function buildSheet(format) {
  if (!sheetItems.length) { say("Sheet is empty — add photos first."); return null; }
  const s = gatherSettings();
  const fd = new FormData();
  const counts = {};
  sheetItems.forEach((id) => { counts[id] = (counts[id] || 0) + 1; });
  const seen = [];
  sheetItems.forEach((id) => {
    if (seen.includes(id)) return;
    seen.push(id);
    const p = photos.find((x) => x.id === id);
    if (p && p.cutoutBlob) fd.append("photos", p.cutoutBlob, "photo-" + id + ".png");
  });
  fd.append("counts", JSON.stringify(seen.map((id) => counts[id])));
  fd.append("copies", "1");
  fd.append("bg", s.bg); fd.append("border", s.border);
  fd.append("border_width", s.border_width); fd.append("border_colour", s.border_colour);
  fd.append("size", s.size); fd.append("brightness", s.brightness);
  fd.append("contrast", s.contrast); fd.append("saturation", s.saturation);
  fd.append("sharpness", s.sharpness); fd.append("softening", s.softening);
  fd.append("format", format);
  say("Building A4 sheet…");
  const resp = await fetch("/api/sheet", { method: "POST", body: fd });
  if (!resp.ok) {
    let msg = "Could not build the sheet (HTTP " + resp.status + ").";
    try { msg = (await resp.json()).error || msg; } catch (e) { /* keep default */ }
    say(msg); alert(msg);
    return null;
  }
  return await resp.blob();
}

function updateSheetUI() {
  $("sheet-count").textContent =
    `${sheetItems.length} photo(s) on the A4 sheet.` +
    (sheetItems.length ? " (6 per row, line by line)" : "");
  const has = sheetItems.length > 0;
  $("download-png-btn").disabled = !has || !sheetBlob;
  $("download-pdf-btn").disabled = !has || !sheetBlob;
  $("print-btn").disabled = !has || !sheetBlob;
}

$("add-sheet-btn").onclick = async () => {
  const ready = readyPhotos();
  if (!ready.length) { say("No ready photos — upload and crop a photo first."); return; }
  const s = gatherSettings();
  ready.forEach((p) => { for (let i = 0; i < s.copies; i++) sheetItems.push(p.id); });
  const blob = await buildSheet("png");
  if (blob) {
    if (sheetBlob) URL.revokeObjectURL(URL.createObjectURL(sheetBlob));
    sheetBlob = blob;
    showSheetPreview(blob);
    say(`${sheetItems.length} photo(s) on the A4 sheet.`);
  }
  updateSheetUI();
};
$("remove-last-btn").onclick = async () => {
  if (!sheetItems.length) { say("Sheet is already empty."); return; }
  sheetItems.pop();
  if (!sheetItems.length) {
    $("sheet-frame").innerHTML = "<span>Add photos to the sheet to see the A4 preview here.</span>";
    sheetBlob = null; say("Sheet is empty.");
  } else {
    const blob = await buildSheet("png");
    if (blob) { sheetBlob = blob; showSheetPreview(blob); say("One photo removed — " + sheetItems.length + " left."); }
  }
  updateSheetUI();
};
$("clear-sheet-btn").onclick = () => {
  sheetItems = []; sheetBlob = null;
  $("sheet-frame").innerHTML = "<span>Add photos to the sheet to see the A4 preview here.</span>";
  say("Sheet cleared."); updateSheetUI();
};

function showSheetPreview(blob) {
  const url = URL.createObjectURL(blob);
  $("sheet-frame").innerHTML = "";
  const img = document.createElement("img");
  img.src = url; img.alt = "A4 sheet preview";
  $("sheet-frame").appendChild(img);
}

function downloadBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
}
$("download-png-btn").onclick = async () => {
  const blob = await buildSheet("png");
  if (blob) { downloadBlob(blob, "a4-sheet.png"); say("A4 sheet PNG downloaded."); }
};
$("download-pdf-btn").onclick = async () => {
  const blob = await buildSheet("pdf");
  if (blob) { downloadBlob(blob, "a4-sheet.pdf"); say("A4 sheet PDF downloaded."); }
};
$("print-btn").onclick = async () => {
  const blob = await buildSheet("png");
  if (!blob) return;
  const url = URL.createObjectURL(blob);
  const area = $("print-area");
  area.style.display = "block";
  area.innerHTML = `<img src="${url}" alt="A4 sheet">`;
  say("Print dialog opening — print at Actual Size / 100%.");
  setTimeout(() => { window.print(); area.style.display = "none"; }, 100);
};

/* ------------------------------------------------------------------- init */
refreshKeyStatus();
updateSheetUI();
say("Ready. Upload photos to start.");
