"use strict";
// Alla adresser är relativa, eftersom appen ligger under HA:s ingress-sökväg.
const $ = id => document.getElementById(id);
const FIELDS = ["q", "camera", "category", "date_from", "date_to"];
let items = [], cursor = null, request = 0, loading = false, current = -1, opening = 0;

function el(tag, props = {}, ...kids) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids.filter(k => k !== null && k !== undefined && k !== ""));
  return node;
}
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : "";

async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) throw new Error(r.status);
  return r.json();
}

function query(before) {
  const p = new URLSearchParams();
  for (const f of FIELDS) if ($(f).value.trim()) p.set(f, $(f).value.trim());
  if ($("show_false").checked) p.set("show_false", "true");
  if (before) p.set("before", before);
  return p;
}

function dayName(day) {
  const d = new Date(day + "T12:00:00"), today = new Date();
  const diff = Math.round((today.setHours(12, 0, 0, 0) - d) / 864e5);
  const date = d.toLocaleDateString("sv-SE", {
    weekday: "long", day: "numeric", month: "long",
    year: d.getFullYear() === today.getFullYear() ? undefined : "numeric"});
  return diff === 0 ? `I dag, ${date}` : diff === 1 ? `I går, ${date}` : date;
}

// Djur visas med art när AI:n har angett en: "🐾 Rådjur"
const kind = i => i.species ? `🐾 ${cap(i.species)}` : cap(i.category);

function notes(i) {
  return [i.failed && "AI-analys misslyckades", i.is_false && "Falsklarm",
          !i.event_id && "Ingen AI-data", !i.video_id && "Ingen video"]
    .filter(Boolean).join(" · ");
}

function card(i) {
  const img = el("img", {src: `api/thumb/${i.id}`, loading: "lazy", alt: ""});
  img.onerror = () => img.remove();
  const b = el("button", {type: "button", className: "card"},
    el("span", {className: "pic"}, img),
    el("span", {className: "info"},
      el("span", {className: "meta"}, el("b", {}, i.time.slice(0, 5)), ` ${i.camera_name}`),
      el("span", {className: "what"}, kind(i)),
      i.description && el("span", {className: "desc"}, i.description),
      notes(i) && el("span", {className: "note"}, notes(i))));
  b.onclick = () => open(items.indexOf(i));
  return b;
}

function draw(added) {
  for (const i of added) {
    let grid = $("list").lastElementChild;
    if (!grid || grid.dataset.day !== i.day) {
      $("list").append(el("h2", {}, dayName(i.day)));
      grid = el("div", {className: "grid"});
      grid.dataset.day = i.day;
      $("list").append(grid);
    }
    grid.append(card(i));
  }
}

async function load(reset) {
  if (!reset && (loading || !cursor)) return;
  const mine = ++request;
  loading = true;
  try {
    const r = await api("api/items?" + query(reset ? null : cursor));
    if (mine !== request) return;
    if (reset) { items = []; $("list").replaceChildren(); }
    items.push(...r.items);
    cursor = r.next;
    draw(r.items);
    $("message").textContent = items.length ? "" :
      [...query()].length ? "Inga händelser matchar." : "Inga händelser än. Öppna Status för att se vad appen hittar.";
  } catch {
    if (mine === request) $("message").textContent = "Kunde inte hämta händelser. Försök igen om en stund.";
  } finally {
    if (mine === request) loading = false;
  }
  if (mine === request && cursor && $("more").getBoundingClientRect().top < innerHeight + 600) load(false);
}

function changed() {
  $("clear").hidden = ![...query()].length;
  load(true);
}

async function loadFilters() {
  const f = await api("api/filters");
  const fill = (id, options) => {
    const sel = $(id), old = sel.value;
    sel.length = 1;
    for (const [value, text] of options) sel.add(new Option(text, value));
    sel.value = old;
    if (sel.selectedIndex < 0) sel.selectedIndex = 0;
  };
  fill("camera", f.cameras.filter(c => c.id).map(c => [c.id, c.name]));
  fill("category", f.categories.map(c => [c, cap(c)]));
}

function stopVideo() {
  const v = $("clip-body").querySelector("video");
  if (v) { v.onerror = null; v.pause(); v.removeAttribute("src"); v.load(); }
}

/**
 * Zooma med nyp och flytta med drag. Med onTap öppnar ett tryck något annat;
 * utan onTap zoomar dubbeltryck och mushjul. Returnerar en funktion som återställer.
 */
function zoomable(box, img, onTap) {
  const MAX = 8, fingers = new Map();
  let s = 1, x = 0, y = 0, moved = false, lastTap = 0;
  const point = e => {
    const r = box.getBoundingClientRect();
    return {x: e.clientX - r.left - r.width / 2, y: e.clientY - r.top - r.height / 2};
  };
  function apply() {
    const w = box.clientWidth, h = box.clientHeight, nw = img.naturalWidth, nh = img.naturalHeight;
    const fit = nw && nh ? Math.min(w / nw, h / nh) : 0; // 0 tills bilden har laddats
    const mx = Math.max(0, (nw * fit * s - w) / 2), my = Math.max(0, (nh * fit * s - h) / 2);
    x = Math.min(mx, Math.max(-mx, x));
    y = Math.min(my, Math.max(-my, y));
    img.style.transform = s === 1 ? "" : `translate(${x}px, ${y}px) scale(${s})`;
    box.style.touchAction = s === 1 && onTap ? "pan-y" : "none"; // sidan går att skrolla tills man zoomat
  }
  function zoom(to, p) { // punkten p ligger kvar under fingret
    to = Math.min(MAX, Math.max(1, to));
    x = p.x - (p.x - x) * to / s;
    y = p.y - (p.y - y) * to / s;
    s = to;
    apply();
  }
  const middle = () => {
    const [a, b] = [...fingers.values()];
    return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) || 1};
  };
  box.onpointerdown = e => {
    if (e.button) return;
    if (!fingers.size) moved = false;
    if (fingers.size < 2) fingers.set(e.pointerId, {...point(e), x0: e.clientX, y0: e.clientY});
    if (fingers.size === 2) moved = true;
    try { box.setPointerCapture(e.pointerId); } catch { /* pekaren är redan borta */ }
  };
  box.onpointermove = e => {
    const old = fingers.get(e.pointerId);
    if (!old) return;
    const before = fingers.size === 2 ? middle() : null, now = point(e);
    if (Math.hypot(e.clientX - old.x0, e.clientY - old.y0) > 8) moved = true;
    fingers.set(e.pointerId, {...old, ...now});
    if (before) {
      const after = middle();
      x += after.x - before.x;
      y += after.y - before.y;
      zoom(s * after.d / before.d, after);
    } else if (s > 1) {
      x += now.x - old.x;
      y += now.y - old.y;
      apply();
    }
  };
  box.onpointerup = e => {
    if (!fingers.delete(e.pointerId) || fingers.size || moved) return;
    if (onTap) return onTap();
    const double = e.timeStamp - lastTap < 350;
    lastTap = double ? 0 : e.timeStamp;
    if (double) zoom(s > 1 ? 1 : 3, point(e));
  };
  box.onpointercancel = e => fingers.delete(e.pointerId);
  if (!onTap) box.onwheel = e => { e.preventDefault(); zoom(s * Math.exp(-e.deltaY / 300), point(e)); };
  // Utan detta startar ett snabbt drag en glidrörelse i webbläsaren som sväljer nästa tryck.
  box.addEventListener("touchmove", e => {
    if (e.cancelable && (s > 1 || e.touches.length > 1)) e.preventDefault();
  }, {passive: false});
  img.draggable = false;
  const reset = () => { s = 1; x = y = 0; fingers.clear(); apply(); };
  reset();
  return reset;
}

const resetZoom = zoomable($("zoom").querySelector(".zoombox"), $("zoom").querySelector("img"));
function fullscreen(img) {
  const big = $("zoom").querySelector("img");
  big.src = img.src;
  big.alt = img.alt;
  $("zoom").showModal();
  resetZoom();
}

const LABEL = {lag: "Låg", hog: "Hög"};
const CODEC = {h264: "H.264", hevc: "H.265"};
const saved = {
  get: () => { try { return localStorage.getItem("quality"); } catch { return null; } },
  set: q => { try { localStorage.setItem("quality", q); } catch { /* privat läge */ } },
};

/** Spelare med kvalitetsval när klippet finns både låg- och högupplöst. */
function player(d, download, reveal) {
  const all = d.qualities.length ? d.qualities : [d.video];
  const video = el("video", {controls: true, preload: "metadata", poster: `api/thumb/${d.id}`});
  video.setAttribute("playsinline", "");
  const stage = el("div", {className: "stage"}, video);
  const info = el("span", {className: "meta"});
  const error = el("p", {className: "error", hidden: true});
  const buttons = all.length > 1 ? all.map(v => {
    const b = el("button", {type: "button"}, LABEL[v.quality]);
    b.onclick = () => { reveal(); saved.set(v.quality); show(v, video.currentTime, !video.paused); };
    return b;
  }) : [];
  let now;
  const describe = () => {
    const mb = now.size / 1e6, number = x => x.toLocaleString("sv-SE", {maximumFractionDigits: 1});
    info.textContent = [
      video.videoWidth && `${video.videoWidth}×${video.videoHeight}`, CODEC[now.codec] || now.codec,
      `${number(mb)} MB`, now.duration && `${number(mb * 8 / now.duration)} Mbit/s`].filter(Boolean).join(" · ");
  };
  function show(v, at, play) {
    now = v;
    error.hidden = true;
    buttons.forEach((b, n) => b.setAttribute("aria-pressed", all[n] === v));
    download.href = `api/video/${v.id}?download=1`;
    video.onloadedmetadata = () => {
      describe();
      const start = at ?? (v.offset > 5 ? v.offset - 3 : 0);
      if (start) video.currentTime = start;
      if (play) video.play().catch(() => {});
    };
    video.onerror = () => {
      const other = all.find(x => x !== v);
      error.textContent = `Videon går inte att spela här${v.codec ? ` (format: ${CODEC[v.codec] || v.codec})` : ""}. ` +
        (other ? `Välj ${LABEL[other.quality].toLowerCase()} kvalitet eller ladda ner den.` : "Ladda ner den i stället.");
      error.hidden = false;
    };
    video.src = `api/video/${v.id}`;
    describe();
  }
  show(all.find(v => v.quality === saved.get()) || all[0]);
  const bar = el("div", {className: "quality"},
    buttons.length ? el("span", {className: "choice", role: "group", ariaLabel: "Kvalitet"}, ...buttons) : "", info);
  return [stage, bar, error];
}

function facts(d) {
  const a = d.animal, v = d.vehicle, list = x => Array.isArray(x) ? x.join(", ") : x;
  const rows = [
    ["Art", list(a.species)], ["Storlek", a.size], ["Färg", a.color || v.color],
    ["Bedömning", a.uncertainty_note], ["Modell", v.model], ["Regnr", v.license_plate],
    ["Utlöst av", d.sensor_type], ["Fil", d.video && d.video.path]];
  const dl = el("dl");
  for (const [k, x] of rows) if (x) dl.append(el("dt", {}, k), el("dd", {}, cap(String(x))));
  return dl;
}

function open(index) {
  if (items[index]) show(items[index], index);
}

/** Visar en händelse. index är -1 när den inte finns i listan. */
async function show(i, index) {
  const mine = ++opening;
  current = index;
  $("prev").disabled = index <= 0;
  $("next").disabled = index < 0 || index === items.length - 1 && !cursor;
  if (!$("clip").open) $("clip").showModal();
  let d;
  try { d = await api(`api/items/${i.id}`); } catch {
    if (mine === opening) { stopVideo(); $("clip-body").replaceChildren(el("p", {className: "text"}, "Händelsen finns inte längre.")); }
    return;
  }
  if (mine !== opening || !$("clip").open) return;
  stopVideo();
  const snap = n => `api/snap/${d.event_id}/${n}`;
  const download = el("a", {className: "btn", download: ""}, "Ladda ner video");
  const [stage, ...under] = d.video ? player(d, download, () => select(0))
    : [el("div", {className: "stage"})];
  const video = stage.querySelector("video");
  const still = el("img");
  const frame = el("div", {className: "zoombox", hidden: true, tabIndex: 0, role: "button",
    ariaLabel: "Visa bilden i helskärm"}, still);
  const enlarge = () => fullscreen(still);
  const resetStill = zoomable(frame, still, enlarge);
  frame.onkeydown = e => { if (e.key === "Enter") enlarge(); };
  stage.append(frame);

  // Raden under spelaren: videon först (nummer 0), sedan stillbilderna.
  const tile = (n, src, label) => {
    const img = el("img", {src, alt: ""});
    img.onerror = () => { img.style.visibility = "hidden"; };
    const b = el("button", {type: "button", ariaLabel: label, title: label}, img,
      n === 0 ? el("span", {className: "play"}) : "");
    b.dataset.n = n;
    b.onclick = () => select(n);
    return b;
  };
  const tiles = [
    ...(video ? [tile(0, `api/poster/${d.video.id}`, "Visa videon")] : []),
    ...d.snaps.map(n => tile(n, snap(n), `Visa stillbild ${n}`))];
  const strip = el("div", {className: "snaps"}, ...(tiles.length > 1 ? tiles : []));
  strip.style.setProperty("--tiles", tiles.length);
  function select(n) {
    for (const t of tiles) t.setAttribute("aria-pressed", Number(t.dataset.n) === n);
    if (n && video) video.pause();
    if (video) video.hidden = n > 0;
    frame.hidden = n === 0;
    resetStill();
    if (n) { still.src = snap(n); still.alt = `Stillbild ${n}`; }
  }
  select(video ? 0 : d.snaps[0] ?? 0);
  $("clip-body").replaceChildren(stage, ...under, strip, el("div", {className: "text"},
    el("h3", {id: "clip-title"}, d.title || kind(d)),
    el("span", {className: "meta"}, `${dayName(d.day)} kl. ${d.time} · ${d.camera_name} · ${kind(d)}`),
    d.description && el("p", {}, d.description),
    d.waiting ? el("span", {className: "note"}, "Videon är inte klar än. Den visas här när den är färdig.")
      : notes(d) && el("span", {className: "note"}, notes(d)),
    facts(d), el("div", {className: "row"},
      d.video && download)));
  $("clip").scrollTop = 0;
  if (d.waiting) awaitVideo(i, mine);
}

/** Visar händelsen på nytt när videon har spelats in, eller när det är för sent att vänta. */
function awaitVideo(i, mine) {
  setTimeout(async () => {
    if (mine !== opening || !$("clip").open) return;
    const d = await api(`api/items/${i.id}`).catch(() => null);
    if (mine !== opening || !$("clip").open) return;
    if (d && !d.waiting && !$("zoom").open) show(i, current);
    else awaitVideo(i, mine);
  }, 5000);
}

async function step(by) {
  if (current + by >= items.length) await load(false);
  open(current + by);
}

function cleaning(c) {
  const days = n => n ? `i ${n} dagar` : "för alltid";
  const last = c.last;
  return [`Sparar AI-data ${days(c.log_days)}, stillbilder ${days(c.snapshot_days)} och videor ${days(c.recordings_days)}. `,
    last ? `Senast ${last.time}: ${last.lines} loggrader, ${last.images} bilder och ${last.days} dagar med videor borttagna. ` : "Inte körd än.",
    ...(last ? last.errors : []).map(e => el("span", {className: "note"}, e))];
}

function notices(n) {
  if (!n.targets.length) return ["Avstängda. Lägg till mottagare i appens konfiguration."];
  const result = el("span", {role: "status"});
  const b = el("button", {type: "button"}, "Skicka testnotis");
  b.onclick = async () => {
    b.disabled = true;
    result.textContent = "Skickar…";
    try {
      const r = await api("api/notify/test", {method: "POST"});
      result.replaceChildren(...r.map(x => el("span", {className: x.error ? "note" : "sent"},
        `${x.target}: ${x.error || "skickad"}`)));
    } catch { result.textContent = "Kunde inte skicka."; }
    b.disabled = false;
  };
  return [`Till ${n.targets.join(", ")}. `, n.last_sent && `Senast skickad ${n.last_sent}. `,
    n.last_error && el("span", {className: "note"}, `Senaste fel: ${n.last_error}`),
    el("div", {className: "test"}, b, result)].filter(Boolean);
}

async function showStatus() {
  const box = $("status-body");
  $("status").showModal();
  try {
    const s = await api("api/status");
    const place = (name, x) => [el("dt", {}, name),
      el("dd", {}, el("code", {}, x.path), " ", x.ok ? "finns" : el("span", {className: "note"}, "hittas inte"))];
    const dl = el("dl", {}, ...place("Inspelningar", s.recordings), ...place("AI-logg", s.ai_log),
      ...place("Stillbilder", s.snapshots),
      el("dt", {}, "Videor"), el("dd", {}, s.videos + (s.unprobed ? ` (${s.unprobed} analyseras)` : "")),
      el("dt", {}, "AI-händelser"), el("dd", {}, `${s.events}, varav ${s.linked} kopplade till video`),
      el("dt", {}, "Trasiga loggrader"), el("dd", {}, String(s.ai_log.bad)),
      el("dt", {}, "Notiser"), el("dd", {}, ...notices(s.notify)),
      el("dt", {}, "Städning"), el("dd", {}, ...cleaning(s.cleanup)));
    const samples = s.samples.map(v => el("p", {}, el("code", {}, v.path), el("br"),
      `Kamera: ${v.camera || "okänd"} · Typ: ${v.type} · Start: ${v.start} (${v.from_name ? "ur namnet" : "ur filens ändringstid"})`));
    box.replaceChildren(el("div", {className: "text"}, dl,
      samples.length ? el("strong", {}, "Så tolkas de senaste filerna") : "", ...samples));
  } catch { box.replaceChildren(el("p", {className: "text"}, "Kunde inte hämta status.")); }
}

// Datumfälten: texten är åååå-mm-dd, värdet som filtrerar ligger i det inbyggda fältet.
for (const id of ["date_from", "date_to"]) {
  const text = $(id + "_text"), native = $(id);
  const format = s => {
    const d = s.replace(/\D/g, "").slice(0, 8);
    return [d.slice(0, 4), d.slice(4, 6), d.slice(6)].filter(Boolean).join("-");
  };
  const apply = done => {
    const before = native.value;
    native.value = text.value.length === 10 ? text.value : "";
    text.setAttribute("aria-invalid", Boolean(text.value && !native.value && (done || text.value.length === 10)));
    if (native.value !== before) changed();
  };
  text.oninput = () => {
    if (text.selectionStart === text.value.length) text.value = format(text.value);
    apply(false);
  };
  text.onchange = () => { text.value = format(text.value); apply(true); };
  native.onclick = () => { try { native.showPicker(); } catch { /* öppnas av webbläsaren själv */ } };
  native.onchange = () => { text.value = native.value; text.setAttribute("aria-invalid", "false"); changed(); };
}

let timer;
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(changed, 250); };
for (const f of ["camera", "category", "show_false"]) $(f).onchange = changed;
$("filters").onsubmit = e => { e.preventDefault(); $("q").blur(); };
$("clear").onclick = () => { $("filters").reset();
  for (const id of ["date_from_text", "date_to_text"]) $(id).setAttribute("aria-invalid", "false");
  changed();
 };
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("close").onclick = () => $("clip").close();
$("clip").onclose = () => { opening++; stopVideo(); $("clip-body").replaceChildren(); leaveLink(); };
$("clip").onkeydown = e => {
  if (e.target.tagName === "VIDEO") return;
  if (e.key === "ArrowLeft" && current > 0) step(-1);
  if (e.key === "ArrowRight" && !$("next").disabled) step(1);
};
$("zoom-close").onclick = () => $("zoom").close();
$("zoom").onclose = () => { $("zoom").querySelector("img").removeAttribute("src"); };
addEventListener("resize", resetZoom);
$("status-btn").onclick = showStatus;
$("status-close").onclick = () => $("status").close();
new IntersectionObserver(e => { if (e[0].isIntersecting) load(false); }, {rootMargin: "600px"}).observe($("more"));

// Hämta nytt var 30:e sekund när listan ligger överst och inget klipp är öppet.
setInterval(async () => {
  if (document.hidden || loading || $("clip").open || scrollY > 100) return;
  const mine = request;
  try {
    const r = await api("api/items?" + query());
    const sig = list => JSON.stringify(list.slice(0, r.items.length));
    if (mine === request && !$("clip").open && scrollY <= 100 && sig(r.items) !== sig(items)) {
      load(true);
      loadFilters().catch(() => {});
    }
  } catch { /* nästa varv */ }
}, 30000);

loadFilters().catch(() => {});
const first = load(true);

// Länkar från notiser: HA:s panel /app/<slug>/<händelse> skickar slutet av adressen hit.
let linked = "";
async function openLink(key) {
  await first;
  if (key !== linked) return;
  const i = await api(`api/items/${encodeURIComponent(key)}`).catch(() => ({id: encodeURIComponent(key)}));
  const place = () => items.findIndex(x => x.id === i.id);
  if (place() < 0) await load(true);  // ny sedan listan hämtades
  if (key !== linked) return;
  for (const id of ["zoom", "status"]) if ($(id).open) $(id).close();
  show(i, place());
}
function leaveLink() {
  if (!linked) return;
  parent.postMessage({type: "home-assistant/navigate", path: `/app/${document.body.dataset.slug}`,
    options: {replace: true}}, "*");
}
addEventListener("message", e => {
  if (parent === window || e.source !== parent || e.data?.type !== "home-assistant/properties") return;
  let key = (e.data.route?.path || "").split("/").filter(Boolean).pop() || "";
  try { key = decodeURIComponent(key); } catch { /* redan avkodad */ }
  if (key === document.body.dataset.slug) key = "";
  if (key === linked) return;  // panelen skickar samma adress igen, t.ex. när telefonen vrids
  linked = key;
  if (key) openLink(key);
});
if (parent !== window) parent.postMessage({type: "home-assistant/subscribe-properties"}, "*");
