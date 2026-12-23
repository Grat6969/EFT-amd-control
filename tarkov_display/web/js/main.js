// App shell: sidebar, header, routing, live updates from the app.

import { openItem, setItemOpener, thumb } from "./components.js";
import { close as closeItem, openItemPanel, refreshPanel } from "./item.js";
import { ALWAYS, hidden, NAV, noteOpened, PAGES, startPage } from "./layout.js";
import { fmt, h, icon, mount, tarkovTime, toast, TOKEN } from "./lib.js";
import { onGameEvent } from "./link.js";
import { drawRaidClock } from "./raidclock.js";
import { drawRecapChip, openRecap, startRecap } from "./recap.js";
import { dataset, emit, invalidate, loadBoot, loadItems, on, peek, searchItems, setPricewatch, store } from "./store.js";

const VIEW_NAMES = new Set(PAGES.map(([name]) => name));
// A popped-out map window (opened from the Maps page): just the map, no sidebar.
const POPOUT = new URLSearchParams(location.search).has("popout");

let content, titleEl, subEl, navEl, statusEl, footEl;
let current = { name: null, cleanup: null };

function logo() {
  return h("div.logo",
    h("svg", { viewBox: "0 0 32 32", width: 30, height: 30, "aria-hidden": "true" },
      h("polygon", { points: "16,2 28,9 28,23 16,30 4,23 4,9", fill: "none", stroke: "var(--accent)", "stroke-width": 2 }),
      h("circle", { cx: 16, cy: 16, r: 5, fill: "none", stroke: "var(--accent)", "stroke-width": 2 }),
      h("path", { d: "M16 7v5M16 20v5M7 16h5M20 16h5", stroke: "var(--accent)", "stroke-width": 2, "stroke-linecap": "round" })),
    h("div.logo-text", h("div.logo-name", "RAIDREADY"), h("div.logo-sub", "FOR TARKOV")));
}

function shell() {
  const app = document.getElementById("app");
  if (POPOUT) {
    // The rest of the shell is built but never shown, so the code that
    // updates it works unchanged.
    [navEl, footEl, titleEl, subEl, statusEl] = ["nav", "div", "h1", "div", "div"].map((t) => h(t));
    content = h("main.content.popout-content");
    document.body.classList.add("popout");
    mount(app, content);
    return;
  }
  navEl = h("nav.nav");
  footEl = h("div.side-foot");
  titleEl = h("h1");
  subEl = h("div.page-sub");
  statusEl = h("div.status-chips");
  content = h("main.content");
  mount(app,
    h("aside.sidebar", logo(), navEl, footEl),
    h("div.main",
      h("header.topbar", h("div.titles", titleEl, subEl), globalSearch(), statusEl),
      content));
  drawNav();
}

function drawNav() {
  const pinned = (store.progress?.pinned || []).filter((id) => !(store.progress?.tasks || []).includes(id)).length;
  const cheap = store.pricewatch?.cheap?.length || 0, high = store.pricewatch?.high?.length || 0;
  const counts = {
    raid: pinned ? [pinned, `${pinned} pinned`] : null,
    pricewatch: cheap + high ? [cheap + high, `${cheap} cheap now, ${high} selling high`] : null,
  };
  // Pages you hid stay out, except the one that's open.
  const off = hidden("pages");
  const groups = NAV.map(([group, items]) => [group, items.filter(([name]) => !off.has(name) || name === current.name || name === ALWAYS)]);
  mount(navEl, groups.filter(([, items]) => items.length).map(([group, items]) => h("div.nav-group",
    h("div.nav-label", group),
    items.map(([name, label, ic]) => h("a.nav-link" + (current.name === name ? ".active" : ""), { href: "#/" + name },
      icon(ic, 18), h("span", label), counts[name] ? h("span.nav-count", { title: counts[name][1] }, String(counts[name][0])) : null)))));
}

// A note when items join the price watch's lists (with background checks on).
function announceDeals(news) {
  const joined = [...(news?.cheap || []).map((id) => ["cheap", id]), ...(news?.high || []).map((id) => ["high", id])];
  if (!joined.length) return;
  const w = store.pricewatch || {};
  if (joined.length === 1) {
    const [kind, id] = joined[0];
    const e = (w[kind] || []).find((x) => x.id === id);
    if (!e) return;
    toast(`Price watch: ${e.name} is ${fmt.pct(Math.abs(e.diff))} ${kind === "cheap" ? "below" : "above"} its weekly average (${fmt.rub(e.low)})`,
      { action: () => openItem(e.id), actionLabel: "Details", timeout: 12000 });
    return;
  }
  const cheap = news.cheap?.length || 0, high = news.high?.length || 0;
  const parts = [cheap ? `${cheap} new cheap now` : "", high ? `${high} new selling high` : ""].filter(Boolean);
  toast(`Price watch: ${parts.join(", ")}`, { action: () => { location.hash = "#/pricewatch"; }, actionLabel: "Show", timeout: 12000 });
}

function drawFoot() {
  const st = store.state || {};
  const upd = st.update || {};
  mount(footEl,
    h("a.mode-pill." + (st.gameMode === "pve" ? "pve" : "pvp"), { href: "#/settings", title: "Change game mode in Settings" },
      st.gameMode === "pve" ? "PvE" : "PvP"),
    upd.available
      ? h("a.update-pill", { href: "#/settings?update=1", title: "A new version is available" }, icon("download", 14), `Update to ${upd.latest}`)
      : h("span.version", `v${store.boot?.version || ""}`));
}

// In-game time for both raid times (left / right), updated every few seconds.
const clockEl = h("span.chip-status.tclock", { title: "Tarkov time for the two raid times. 21:00-06:00 counts as night (Insomnia, Thirsty). Factory and Labs have fixed times." });
const raidEl = h("span.chip-status.raid-clock");
const recapEl = h("button.chip-status.recap-chip", { type: "button", title: "Tick the quest parts you did in your last raid", onclick: () => { openRecap(); recapEl.style.display = "none"; } });
const scavEl = h("a.chip-status.scav-chip", { href: "#/settings", title: "Scav cooldown, from your last Scav raid in the logs. Set your cooldown in Settings → Game log reader." });
function drawClock() {
  drawRaidClock(raidEl);
  drawRecapChip(recapEl);
  const scav = store.state?.scav;
  if (scav?.readyAt) {
    const left = scav.readyAt * 1000 - Date.now();
    scavEl.classList.toggle("on", left <= 0);
    mount(scavEl, icon("skull", 14), left > 0 ? `Scav ${fmt.countdown(left)}` : "Scav ready");
    scavEl.style.display = "";
  } else {
    scavEl.style.display = "none";
  }
  const a = tarkovTime(true), b = tarkovTime(false);
  mount(clockEl, icon(a.night && b.night ? "eye" : "sun", 14),
    h("span" + (a.night ? ".tnight" : ""), a.text), h("span.muted", " / "), h("span" + (b.night ? ".tnight" : ""), b.text));
}

function drawStatus() {
  const st = store.state || {};
  const watcher = st.watcher || "";
  const active = watcher.includes("applied");
  const pricesAge = st.prices?.updated ? fmt.ago(st.prices.updated) : "never";
  mount(statusEl,
    raidEl,
    recapEl,
    scavEl,
    clockEl,
    h("a.chip-status" + (active ? ".on" : ""), { href: "#/display", title: watcher },
      h("span.dot"), active ? `Display: ${st.profile}` : st.paused ? "Display paused" : "Game not focused"),
    h("span.chip-status" + (st.prices?.error && !st.prices?.count ? ".bad" : ""), { title: st.prices?.error || "Flea and trader prices" },
      icon("clock", 14), `Prices ${pricesAge}`));
}

// -- global search ----------------------------------------------------------------

function globalSearch() {
  const results = h("div.gs-results");
  const input = h("input", { type: "search", placeholder: "Search items, quests, maps…  (Ctrl+K)", spellcheck: "false" });
  let sel = 0, entries = [];
  const choose = (e) => { results.classList.remove("open"); input.value = ""; e.go(); };
  const draw = () => {
    const q = input.value.trim();
    if (!q) { results.classList.remove("open"); return; }
    const items = searchItems(q, 6).map((it) => ({ kind: "Item", label: it.name, sub: it.short, icon: it.icon, go: () => openItem(it.id) }));
    const ql = q.toLowerCase();
    const quests = (peek("tasks") || []).filter((t) => t.name.toLowerCase().includes(ql)).slice(0, 4)
      .map((t) => ({ kind: "Quest", label: t.name, sub: t.trader?.name, go: () => { location.hash = `#/quests?q=${encodeURIComponent(t.name)}`; } }));
    const maps = (peek("maps") || []).filter((m) => m.name.toLowerCase().includes(ql)).slice(0, 3)
      .map((m) => ({ kind: "Map", label: m.name, sub: m.players ? `${m.players} players` : "", go: () => { location.hash = `#/maps/${m.normalizedName}`; } }));
    // A page, by the start of its name: also the way to one you hid from the sidebar.
    const pages = ql.length < 2 ? [] : PAGES.filter(([, label]) => label.toLowerCase().startsWith(ql))
      .map(([name, label, ic]) => ({ kind: "Page", label, sub: "", ic, go: () => { location.hash = `#/${name}`; } }));
    entries = [...pages, ...items, ...quests, ...maps];
    if (!entries.length) entries = [{ kind: "", label: `No matches for “${q}”`, go: () => {} }];
    sel = Math.min(sel, entries.length - 1);
    mount(results, entries.map((e, i) => h("button.gs-row" + (i === sel ? ".sel" : ""), { type: "button", onmousedown: (ev) => { ev.preventDefault(); choose(e); } },
      e.icon !== undefined ? thumb(e.icon, 28) : h("span.gs-kind-ic", icon(e.ic || (e.kind === "Quest" ? "quests" : e.kind === "Map" ? "maps" : "search"), 16)),
      h("span.gs-label", e.label), e.sub ? h("span.gs-sub", e.sub) : null, e.kind ? h("span.gs-kind", e.kind) : null)));
    results.classList.add("open");
  };
  input.addEventListener("input", () => { sel = 0; draw(); });
  input.addEventListener("focus", () => { dataset("tasks").catch(() => {}); dataset("maps").catch(() => {}); draw(); });
  input.addEventListener("blur", () => setTimeout(() => results.classList.remove("open"), 120));
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, entries.length - 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    else if (e.key === "Enter" && entries[sel]) { choose(entries[sel]); input.blur(); }
    else if (e.key === "Escape") { input.value = ""; draw(); input.blur(); }
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); input.focus(); input.select(); }
  });
  return h("div.gsearch", icon("search", 16), input, results);
}

// -- routing ---------------------------------------------------------------------------

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, query] = raw.split("?");
  const [name, ...rest] = path.split("/").filter(Boolean);
  return { name: POPOUT ? "maps" : VIEW_NAMES.has(name) ? name : "home", rest: rest.map(decodeURIComponent), query: Object.fromEntries(new URLSearchParams(query || "")) };
}

async function route() {
  const { name, rest, query } = parseHash();
  closeItem();
  if (current.cleanup) { try { current.cleanup(); } catch (e) { console.error(e); } }
  current = { name, cleanup: null };
  if (!POPOUT) noteOpened(name);
  drawNav();
  const mod = await import(`./views/${name}.js`);
  if (current.name !== name) return;
  const view = mod.default;
  titleEl.textContent = view.title;
  subEl.textContent = view.subtitle || "";
  document.title = POPOUT ? "Map · RaidReady" : `${view.title} · RaidReady`;
  const root = h("div.view.view-" + name);
  mount(content, root);
  content.scrollTop = 0;
  try {
    current.cleanup = (await view.render(root, { rest, query, popout: POPOUT })) || null;
  } catch (e) {
    console.error(e);
    mount(root, h("div.error-box", icon("alert", 20), h("div", h("strong", "Something went wrong on this page"), h("div.muted", String(e.message || e)))));
  }
}

// -- live updates -------------------------------------------------------------------------

let reconnecting = false;
function connect() {
  const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
  const json = (fn) => (e) => { try { fn(JSON.parse(e.data)); } catch (err) { console.error(err); } };
  es.addEventListener("state", json((s) => {
    const prevPrices = store.state?.prices?.updated;
    store.state = s;
    drawStatus(); drawFoot(); drawClock();
    if (s.prices?.updated && s.prices.updated !== prevPrices && prevPrices !== undefined) loadItems().catch(() => {});
    emit("state");
  }));
  es.addEventListener("data", json((d) => { invalidate(d.name); emit("data", d.name); }));
  es.addEventListener("progress", json((p) => { store.progress = p; emit("progress"); }));
  es.addEventListener("markers", json((m) => { store.markers = m; emit("markers"); }));
  es.addEventListener("pricewatch", json((w) => { setPricewatch(w); drawNav(); announceDeals(w.new); }));
  es.addEventListener("display", json((d) => { store.display = d; emit("display"); }));
  es.addEventListener("scan", json((s) => {
    store.scans.unshift(s);
    emit("scan", s);
    if (s.auto) return;  // hover price checks show next to the mouse in game, not here
    if (s.item) toast(`Price check: ${s.item.name}`, { action: () => openItem(s.item.id), actionLabel: "Details" });
    else toast(s.error ? `Price check failed: ${s.error}` : "Price check: couldn't identify the item", { kind: "warn" });
  }));
  es.addEventListener("update", json((u) => { store.state.updating = u; emit("update", u); }));
  es.addEventListener("gamelog", json(onGameEvent));
  es.addEventListener("position", json((p) => emit("position", p)));
  es.addEventListener("sync", json((s) => emit("sync", s)));
  es.addEventListener("profile", json((p) => emit("profile", p)));
  es.addEventListener("restarting", () => overlay("Restarting with the new version…"));
  es.addEventListener("reload", () => location.reload());
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED || !reconnecting) waitForServer(es);
  };
}

function overlay(text) {
  if (document.querySelector(".overlay")) return;
  document.body.appendChild(h("div.overlay", h("div.overlay-box", h("span.spinner"), text)));
}

async function waitForServer(es) {
  if (reconnecting) return;
  reconnecting = true;
  setTimeout(() => { if (reconnecting) overlay("Reconnecting to the app…"); }, 2500);
  for (let i = 0; i < 600; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const res = await fetch("/api/hello", { cache: "no-store" });
      if (!res.ok) continue;
      const ok = await fetch("/api/state", { headers: { "X-Token": TOKEN }, cache: "no-store" });
      if (ok.status === 403 || es.readyState === EventSource.CLOSED) { location.reload(); return; }
      if (ok.ok) { reconnecting = false; document.querySelector(".overlay")?.remove(); return; }
    } catch { /* still down */ }
  }
}

// -- boot ------------------------------------------------------------------------------------

async function boot() {
  try {
    await loadBoot();
  } catch (e) {
    mount(document.getElementById("app"), h("div.boot", h("div", "Couldn't start: " + e.message)));
    return;
  }
  shell();
  drawFoot();
  drawStatus();
  setItemOpener(openItemPanel);
  loadItems().catch((e) => toast("Couldn't load prices: " + e.message, { kind: "bad" }));
  ["cashoffers", "flea", "tasks", "hideout"].forEach((n) => dataset(n).catch(() => {}));
  on((kind) => {
    if (kind === "progress" || kind === "items") refreshPanel();
    if (kind === "progress" || kind === "layout") drawNav();
  });
  // Opened without a page in the address, as the app opens its window: the one you picked to start on.
  if (!POPOUT && !location.hash.replace(/^#\/?/, "")) history.replaceState(null, "", `#/${startPage()}`);
  window.addEventListener("hashchange", route);
  setInterval(drawStatus, 30000);
  drawClock();
  setInterval(drawClock, 1000);
  if (!POPOUT) startRecap();
  connect();
  await route();
  if (!POPOUT) emit("state");  // a raid that ended while the window was closed
}

boot();
