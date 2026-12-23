// Game log reader and TarkovTracker: settings cards, event list, notifications.

import { api, badge, button, ext, fmt, h, icon, mount, segmented, toast, toggle, TOKEN } from "./lib.js";
import { emit, on, setProgress, store } from "./store.js";

const MODE = { regular: "PvP", pve: "PvE", seasonal: "Seasonal" };

// -- events from the game logs -------------------------------------------------------

export function describeEvent(e) {
  switch (e.kind) {
    case "quest":
      return {
        icon: "quests",
        text: `${e.status === "finished" ? "Finished" : e.status === "failed" ? "Failed" : "Started"} ${e.name || "a quest"}`,
        sub: [e.trader, e.added > 1 ? `+${e.added - 1} earlier quest${e.added > 2 ? "s" : ""} marked done` : null].filter(Boolean).join(" · "),
        kind: e.status === "finished" ? "good" : e.status === "failed" ? "bad" : "",
      };
    case "raid":
      return { icon: "maps", text: `Loading into ${e.name || e.map || "a raid"}`, sub: e.online === false ? "offline raid" : "" };
    case "raid_end":
      return { icon: "exit", text: `Left the raid${e.name ? ` on ${e.name}` : ""}`, sub: e.refreshed ? "refreshing prices" : "" };
    case "spot": {
      const hits = e.done?.length ? e.done : e.unsure || [];
      return { icon: e.done?.length ? "check" : "info", kind: e.done?.length ? "good" : "",
        text: e.done?.length ? `Ticked ${hits.map((x) => x.text).join("; ")}` : `Your screenshot was at ${hits.map((x) => x.text).join(" and ")}`,
        sub: [...new Set(hits.map((x) => x.name))].join(" · ") };
    }
    case "one_raid":
      return { icon: "refresh", text: `Started over: ${(e.quests || []).join(", ")}`, sub: "has to be done in one raid, and wasn't" };
    case "raid_starting": case "raid_started":
      return { icon: "raid", text: `Your raid${e.name ? ` on ${e.name}` : ""} is starting`, sub: "" };
    case "caught_up": {
      const n = (k, word) => (e[k] ? `${e[k]} quest${e[k] === 1 ? "" : "s"} ${word}` : null);
      return { icon: "check", kind: "good", text: "Caught up on what you did while RaidReady was closed",
        sub: [n("finished", "finished"), n("started", "taken"), n("failed", "failed")].filter(Boolean).join(" · ") };
    }
    case "scav_ready":
      return { icon: "skull", kind: "good", text: "Your Scav is ready", sub: "" };
    case "insurance":
      return { icon: "check", kind: "good", text: `Insurance is back${e.name ? ` from ${e.name}` : ""}`,
        sub: [e.count ? `${e.count} item${e.count === 1 ? "" : "s"}` : null, e.hours ? `collect it within ${e.hours} hours` : null].filter(Boolean).join(" · ") };
    case "level_fixed":
      return { icon: "info", text: `Your level is ${e.level}, not ${e.was}`, sub: "older versions misread it from your tarkov.dev profile" };
    case "flea":
      return {
        icon: "items", kind: "good",
        text: `Sold ${e.count > 1 ? `${e.count}× ` : ""}${e.name || "an item"} on the flea`,
        sub: [e.buyer ? `to ${e.buyer}` : null, e.roubles ? fmt.rub(e.roubles) : null].filter(Boolean).join(" · "),
      };
    case "matching":
      return { icon: "clock", text: `Queueing for ${e.name || e.map || "a raid"}`, sub: "" };
    case "mode":
      return { icon: "settings", text: `Tarkov switched to ${MODE[e.gameMode] || e.gameMode}`, sub: "" };
    case "tracker":
      return { icon: "download", kind: "good", text: "Imported from TarkovTracker", sub: importText(e) };
    case "tracker_error":
      return { icon: "alert", kind: "bad", text: "TarkovTracker update failed", sub: e.message };
    case "loadout":
      return { icon: "check", kind: "good", text: "Saved a loadout screenshot", sub: e.synced ? "sending to GitHub" : "on this PC" };
    case "kit_reminder":
      return { icon: "clock", text: "Log the kit you're bringing: open tarkov.dev before this raid ends", sub: "Your phone, or Ctrl+Alt+K · RaidReady checks until the raid ends" };
    case "kit_updated":
      return { icon: "check", kind: "good", text: "Logged the kit you brought into this raid", sub: "" };
    case "kit_missed":
      return { icon: "info", text: "Kit not logged for that raid", sub: "tarkov.dev wasn't opened while you were in it; your usual kit just skips it" };
    case "loadout_error":
      return { icon: "alert", kind: "bad", text: "Loadout screenshot failed", sub: e.message };
    default:
      return { icon: "info", text: e.kind, sub: "" };
  }
}

function importText(s) {
  const parts = [];
  parts.push(`${s.tasks} new quest${s.tasks === 1 ? "" : "s"} done`);
  if (s.hideout) parts.push(`${s.hideout} hideout station${s.hideout === 1 ? "" : "s"} raised`);
  if (s.level) parts.push(`level ${s.level}`);
  if (s.faction) parts.push(s.faction);
  return parts.join(" · ");
}

// Called for every "gamelog" event from the app.
export function onGameEvent(e) {
  store.gameEvents = [e, ...(store.gameEvents || [])].slice(0, 40);
  emit("gamelog", e);
  const d = describeEvent(e);
  if (e.kind === "quest" && e.status === "started") return;  // too chatty
  if (e.kind === "one_raid") return;  // you're loading in: it's in the list on the Home page
  if (e.kind === "spot") { spotToasts(e); return; }
  if (e.kind === "level_fixed") { toast(`${d.text} (${d.sub}). Quests above it are locked again.`, { timeout: 30000 }); return; }
  if (e.kind === "matching") {
    if (e.kit) {
      const lines = e.kit.lines?.length ? e.kit.lines.join(" · ") : "nothing special to bring";
      toast(`Pack check for ${e.name}: ${lines}`, { timeout: 20000, actionLabel: "Raid plan", action: () => { location.hash = "#/raid"; } });
    }
    return;
  }
  if (e.kind === "kit_reminder") {
    toast("To log the kit you're bringing, open your tarkov.dev page any time before this raid ends (your phone works best). RaidReady keeps checking.",
      { kind: "warn", timeout: 30000, actionLabel: "Open tarkov.dev", action: () => api("profile/page", { method: "POST", body: {} }).catch((err) => toast(err.message, { kind: "bad" })) });
    return;
  }
  if (e.kind === "kit_updated") {
    toast("Logged the kit you brought into this raid.", { kind: "good" });
    return;
  }
  if (e.kind === "flea" && e.needed?.length) {
    toast(`You sold ${e.name || "an item"}, but you still need it: ${e.needed.join("; ")}`, { kind: "warn", timeout: 15000,
      actionLabel: "Needed items", action: () => { location.hash = "#/needed"; } });
    return;
  }
  // The raid you're in also comes with the app's state; set it now so the map
  // shows the raid plan's quest markers straight away.
  if (e.kind === "raid_end") {
    if (store.state?.raid) { store.state = { ...store.state, raid: null }; emit("state"); }
    return;
  }
  if (e.kind === "mode") {
    if ((e.gameMode === "regular" || e.gameMode === "pve") && e.gameMode !== store.state.gameMode) {
      toast(`Tarkov is in ${MODE[e.gameMode]} mode, but the app is showing ${MODE[store.state.gameMode] || "another mode"}.`, {
        kind: "warn", timeout: 12000, actionLabel: `Switch to ${MODE[e.gameMode]}`,
        action: () => api("settings", { method: "POST", body: { gameMode: e.gameMode } }).then(() => location.reload()),
      });
    }
    return;
  }
  if (e.kind === "raid") {
    // The map, with markers for the quests in your raid plan (maps.js).
    if (e.normalizedName) {
      store.state = { ...(store.state || {}), raid: Object.fromEntries(["map", "name", "normalizedName", "mapId", "raidId", "time", "scav", "minutes", "started"].map((k) => [k, e[k] ?? null])) };
      emit("state");
    }
    const target = e.normalizedName ? `#/maps/${e.normalizedName}` : null;
    if (e.autoMap && target) location.hash = target;
    toast(d.text, target && !e.autoMap ? { action: () => { location.hash = target; }, actionLabel: "Map" } : {});
    return;
  }
  toast(d.sub ? `${d.text} (${d.sub})` : d.text, { kind: d.kind || "" });
}

// A screenshot on a quest part's spot: what it ticked (with a way back), or
// a button for each when it can't tell which one you did.
function spotToasts(e) {
  const set = (hits, count) => hits.reduce((p, x) => p.then(() => setProgress({ op: "objective", id: x.part, count: x[count] })), Promise.resolve())
    .catch((err) => toast(err.message, { kind: "bad" }));
  const amount = (x) => (x.target > 1 ? ` (${x.after}/${x.target})` : "");
  if (e.done?.length) {
    toast(`Ticked ${e.done.map((x) => x.text + amount(x)).join("; ")}`, { kind: "good", timeout: 15000, actionLabel: "Undo", action: () => set(e.done, "have") });
  }
  if (e.unsure?.length) {
    const same = new Set(e.unsure.map((x) => x.name)).size < e.unsure.length;
    toast(`Your screenshot is at ${e.unsure.length} quests' spots. Which did you do?`, { kind: "warn", timeout: 60000,
      actions: e.unsure.slice(0, 4).map((x) => [same ? x.text : x.name, () => set([x], "after")]) });
  }
}

export function eventList(events, { limit = 8 } = {}) {
  return h("div.list", events.slice(0, limit).map((e) => {
    const d = describeEvent(e);
    return h("div.list-row",
      h("span.ev-ic" + (d.kind ? "." + d.kind : ""), icon(d.icon, 16)),
      h("div.grow", h("div", d.text), d.sub ? h("div.muted.small", d.sub) : null),
      h("span.muted.small", (e.time || "").slice(11, 16)));
  }));
}

// -- settings cards ---------------------------------------------------------------------

function row(title, desc, control) {
  return h("div.setting", h("div.setting-text", h("div.setting-title", title), desc ? h("div.setting-desc", desc) : null), control);
}

function soundRow(title, desc, name, field, st) {
  return row(title, desc, h("div.toolbar",
    button("Play", () => api("sound", { method: "POST", body: { name } })
      .then((r) => { if (!r.played) toast("Sounds only play on Windows.", { kind: "warn" }); }).catch((e) => toast(e.message, { kind: "bad" })), { kind: "ghost small" }),
    toggle("", st[field] !== false, (v) => api("gamelog", { method: "POST", body: { [field]: v } }))));
}

export function logsCard() {
  const box = h("div");
  let scan = null;
  const draw = async () => {
    let st;
    try { st = await api("gamelog"); } catch (e) { mount(box, h("div.muted", e.message)); return; }
    const pathInput = h("input", { type: "text", placeholder: st.detected || "Folder not found automatically", value: st.path, spellcheck: "false", style: { width: "100%" } });
    const status = !st.enabled
      ? badge("Off", "muted")
      : st.folder ? badge(st.running ? "Reading" : "Found", "good") : badge("Logs folder not found", "bad");
    mount(box,
      row("Read Tarkov's log files", "Marks quests done as you finish them, opens the map with your raid plan's quest markers when a raid loads, and shows flea sales.",
        toggle("", st.enabled, async (v) => { await api("gamelog", { method: "POST", body: { enabled: v } }); draw(); })),
      st.enabled ? h("div.note" + (st.folder ? "" : ".warn"), { style: { margin: "4px 0 6px" } }, icon(st.folder ? "info" : "alert", 16),
        h("div", status, " ",
          st.folder ? h("span", h("code", st.folder), st.session ? h("div.small.muted", `Session ${st.session}${st.gameMode ? ` · Tarkov in ${MODE[st.gameMode] || st.gameMode} mode` : ""}${st.historyQuests ? ` · ${st.historyQuests} quests picked up from this session` : ""}`) : null)
            : "Set the folder below (it's the Logs folder inside your Escape from Tarkov install).",
          st.error ? h("div.small", st.error) : null)) : null,
      row("Logs folder", "Leave empty to find it automatically (launcher or Steam install).",
        h("div", { style: { display: "flex", gap: "6px", minWidth: "340px" } }, pathInput,
          button("Save", async () => {
            try { await api("gamelog", { method: "POST", body: { path: pathInput.value } }); toast("Logs folder saved.", { kind: "good" }); draw(); }
            catch (e) { toast(e.message, { kind: "bad" }); }
          }, { kind: "small" }))),
      row("Show the map when you load into a raid", "Opens that map (in a popped-out map window too) with markers for the quests in your raid plan only.",
        toggle("", st.autoMap, (v) => api("gamelog", { method: "POST", body: { autoMap: v } }))),
      row("Refresh prices when you leave a raid", "Gets the latest flea and trader prices from tarkov.dev as soon as a raid ends, so what you brought out shows current prices.",
        toggle("", st.refreshAfterRaid, (v) => api("gamelog", { method: "POST", body: { refreshAfterRaid: v } }))),
      row("Scav cooldown timer", "Your Scav cooldown in minutes as the game shows it (it depends on Fence rep and your hideout). The top bar then counts down from your last Scav raid. 0 = off.",
        h("input.num-input.small", { type: "number", min: 0, max: 120, value: st.scavMinutes || 0,
          onchange: (e) => api("gamelog", { method: "POST", body: { scavMinutes: Number(e.target.value) || 0 } }).then(() => toast("Scav cooldown saved.", { kind: "good" })).catch((err) => toast(err.message, { kind: "bad" })) })),
      row("Show where you are from your screenshots", "When you press Tarkov's screenshot key in a raid, the file's name holds your position. RaidReady reads only the name of the newest one and puts a dot on the map. It never presses the key for you. Low-risk gray area: TarkovMonitor and Tarkov Market do the same.",
        toggle("", st.screenshots, (v) => api("gamelog", { method: "POST", body: { screenshots: v } }).then(() => { toast(v ? "Watching " + st.screenshotFolder : "Stopped.", { kind: "good" }); draw(); }))),
      st.screenshots ? row("Tick quest parts from your screenshots", "Tarkov's logs don't say when one part of a quest is done. Press Tarkov's screenshot key where you've just done it (go there, mark, place, pick up) and RaidReady ticks it, with a way to undo. For quests you've taken in game or pinned.",
        toggle("", st.spotTicks !== false, (v) => api("gamelog", { method: "POST", body: { spotTicks: v } }))) : null,
      row("After a raid, ask what you finished", "When a PMC raid ends, lists the open quest parts of that map so you can tick them in one go. Nothing is ticked unless you do.",
        toggle("", st.recap !== false, (v) => api("gamelog", { method: "POST", body: { recap: v } }))),
      soundRow("Sound when your raid is about to start", "Only while another window is in front of Tarkov.", "raid", "soundRaid", st),
      soundRow("Sound when your Scav is ready", "Needs the Scav cooldown above. Waits until you're out of a raid.", "scav", "soundScav", st),
      row("Remind me to log the kit I'm bringing", "Your usual kit is what you bring into PMC raids, read from a copy of your profile that tarkov.dev takes while you're queued or in the raid (so deaths count, and loot doesn't). tarkov.dev only takes a copy when your page is opened, so when you queue RaidReady reminds you to open it before the raid ends. Your phone works best; Ctrl+Alt+K opens it on the PC. Needs your tarkov.dev profile turned on.",
        toggle("", st.kitReminder !== false, (v) => api("gamelog", { method: "POST", body: { kitReminder: v } }))),
      row("Pack check when you queue", "As soon as you press Ready, shows what your pinned quests on that map need you to bring (keys, markers, items to place), while you can still back out.",
        toggle("", st.packCheck !== false, (v) => api("gamelog", { method: "POST", body: { packCheck: v } }))),
      row("Quests from old logs", "Tarkov keeps logs of earlier sessions. Finds quests you finished in them (and every quest before those).",
        button("Scan old logs", async () => {
          try { scan = await api("gamelog/scan", { method: "POST", body: {} }); drawScan(); }
          catch (e) { toast(e.message, { kind: "bad" }); }
        }, { iconName: "search" })),
      h("div", { id: "scan-result" }),
      h("div.muted.small", { style: { marginTop: "8px" } },
        "Read-only: the app only opens Tarkov's log files to read them; it never touches the game itself."));
    drawScan();
  };
  const drawScan = () => {
    const el = box.querySelector("#scan-result");
    if (!el || !scan) return;
    const modes = Object.entries(scan.modes || {});
    const totalNew = modes.reduce((s, [, m]) => s + m.new, 0);
    const inGame = modes.reduce((s, [, m]) => s + (m.accepted || 0) + (m.failed || 0), 0);
    mount(el, h("div.note", { style: { marginTop: "6px" } }, icon("info", 16), h("div",
      h("div", `Read ${scan.sessions} session${scan.sessions === 1 ? "" : "s"}${scan.first ? ` (${scan.first.replace(/^log_/, "").slice(0, 10)} to ${scan.last.replace(/^log_/, "").slice(0, 10)})` : ""}.`),
      modes.length ? modes.map(([m, r]) => h("div.small", `${MODE[m] || m}: ${r.finished} finished quests found, ${r.new} not marked done yet (including earlier quests).`
        + (r.accepted || r.failed ? ` ${r.accepted || 0} accepted and ${r.failed || 0} failed in game.` : "")))
        : h("div.small", "No finished quests in these logs."),
      totalNew || inGame ? h("div", { style: { marginTop: "8px" } }, button(totalNew ? `Mark ${totalNew} quests done${inGame ? " and note accepted ones" : ""}` : `Note ${inGame} accepted/failed quests`, async () => {
        const res = await api("gamelog/apply", { method: "POST", body: {} });
        const n = Object.values(res.added).reduce((a, b) => a + b, 0);
        toast(n ? `Marked ${n} quests done.` : "Noted which quests you've accepted.", { kind: "good" });
        scan = null;
        mount(el);
      }, { kind: "primary small", iconName: "check" })) : null)));
  };
  draw();
  return box;
}

export function trackerCard() {
  const box = h("div");
  const draw = async () => {
    let st;
    try { st = await api("tracker"); } catch (e) { mount(box, h("div.muted", e.message)); return; }
    const site = `https://${st.domain}`;
    const tokenRow = (mode) => {
      const saved = st.tokens[mode];
      const status = st.status?.[mode];
      const last = st.last?.[mode];
      const input = h("input", { type: "password", placeholder: st.domain === "tarkovtracker.org" ? `${mode === "pve" ? "PVE" : "PVP"}_…` : "API token", autocomplete: "off", spellcheck: "false", style: { width: "220px" } });
      return h("div.setting",
        h("div.setting-text",
          h("div.setting-title", `${MODE[mode]} token`),
          h("div.setting-desc", saved ? h("span", "Saved: ", h("code", saved)) : "Not set"),
          status ? h("div.small" + (status.ok ? ".up" : ".down"), status.message) : null,
          last ? h("div.small.muted", `Last import ${fmt.ago(last.time)}: ${importText(last.summary)}`) : null),
        h("div", { style: { display: "flex", flexDirection: "column", gap: "6px", alignItems: "flex-end" } },
          h("div", { style: { display: "flex", gap: "6px" } }, input,
            button("Save", async () => {
              try { await api("tracker", { method: "POST", body: { token: { mode, value: input.value } } }); toast("Token saved.", { kind: "good" }); draw(); }
              catch (e) { toast(e.message, { kind: "bad" }); }
            }, { kind: "small" })),
          saved ? h("div", { style: { display: "flex", gap: "6px" } },
            button("Test", async () => {
              try { await api("tracker/test", { method: "POST", body: { mode } }); } catch (e) { toast(e.message, { kind: "bad" }); }
              draw();
            }, { kind: "ghost small" }),
            button("Import now", async (ev) => {
              ev.target.closest("button").disabled = true;
              try {
                const s = await api("tracker/import", { method: "POST", body: { mode } });
                toast(`Imported from TarkovTracker: ${importText(s)}`, { kind: "good" });
              } catch (e) { toast(e.message, { kind: "bad" }); }
              draw();
            }, { kind: "primary small", iconName: "download" }),
            button("Remove", async () => { await api("tracker", { method: "POST", body: { token: { mode, value: "" } } }); draw(); }, { kind: "ghost small" })) : null));
    };
    mount(box,
      row("Site", "Which TarkovTracker you use. Changing it removes saved tokens.",
        segmented(st.domains.map((d) => [d, d]), st.domain, async (d) => { await api("tracker", { method: "POST", body: { domain: d } }); draw(); })),
      tokenRow("regular"),
      tokenRow("pve"),
      row("Import when the app starts", "Adds new progress from TarkovTracker every time the app opens. Never removes anything.",
        toggle("", st.autoImport, (v) => api("tracker", { method: "POST", body: { autoImport: v } }))),
      row("Send quests finished in game to TarkovTracker", "Uses the game log reader. The token needs permission to write progress.",
        toggle("", st.push, (v) => api("tracker", { method: "POST", body: { push: v } }))),
      h("div.muted.small", { style: { marginTop: "8px" } }, "Create a token on ", ext(site, st.domain),
        " (your account settings → API tokens). Give it permission to read progress, and to write progress if you want quests sent back. The token is stored encrypted for your Windows account."));
  };
  draw();
  return box;
}

// -- your public profile from tarkov.dev --------------------------------------------------

export function profileCard() {
  const box = h("div");
  let st = null, busy = false;
  const draw = () => {
    if (!st) { mount(box, h("div.muted", "Loading…")); return; }
    const p = st.cached?.profile;
    const stat = (s, label) => s?.raids ? h("div", h("strong", `${label}: `),
      `${s.raids} raids, ${s.survivalRate != null ? Math.round(s.survivalRate * 100) + "% survived" : "?"}, ${s.kills} kills`) : null;
    mount(box,
      h("div.muted.small", { style: { marginBottom: "8px" } },
        "tarkov.dev shows every player's public profile (level, skills, raid stats, current kit). RaidReady can read yours using the account id in Tarkov's logs, ",
        "then raise your level, set your faction, tick achievements and fill the Ask Claude export. Turning this on sends your account id to tarkov.dev."),
      h("div.toolbar",
        toggle("Get my profile from tarkov.dev", st.enabled, async (v) => {
          st = await api("profile", { method: "POST", body: { enabled: v } }); draw();
          if (v) refresh();
        }),
        button(busy ? "Getting it…" : "Get it now", refresh, { kind: "small", iconName: "refresh", disabled: busy || !st.accountId }),
        button("Update via tarkov.dev", openPage, { kind: "ghost small", iconName: "external", disabled: busy || !st.accountId,
          title: "Opens your page on tarkov.dev so it fetches a fresh profile, then reads it 30 seconds later (Ctrl+Alt+K in game)" })),
      h("div.muted.small", "tarkov.dev only fetches a new copy of your profile when your page is opened on its site. ",
        "\"Update via tarkov.dev\" (or Ctrl+Alt+K in game) opens it in your browser, then reads the fresh copy 30 seconds later. ",
        "Only a copy taken while you're queued or in a PMC raid counts toward your usual kit."),
      h("div.muted.small", st.accountId ? `Account id from the logs: ${st.accountId}` : "No account id found yet: turn on the game log reader and start Tarkov once."),
      st.error ? h("div.note.warn", { style: { marginTop: "8px" } }, icon("alert", 16), h("div", st.error)) : null,
      p ? h("div.kv-list", { style: { marginTop: "10px" } },
        h("div", h("strong", p.nickname || "You"), ` · level ${p.level ?? "?"} ${p.side || ""}`,
          h("span.muted.small", ` · fetched ${fmt.ago((st.cached.fetched || 0) * 1000)}`)),
        stat(p.pmc, "PMC"), stat(p.scav, "Scav"),
        p.skills?.length ? h("div.muted.small", p.skills.slice(0, 8).map((x) => `${x.name} ${x.level}`).join(" · ")) : null) : null);
  };
  async function openPage() {
    try {
      await api("profile/page", { method: "POST", body: {} });
      toast("Opened your tarkov.dev page. Let it load; RaidReady reads the fresh profile in 30 seconds.", { timeout: 10000 });
    } catch (e) { toast(e.message, { kind: "bad" }); }
  }
  async function refresh() {
    busy = true; draw();
    try {
      st = await api("profile/refresh", { method: "POST", body: {} });
      toast("Profile updated from tarkov.dev.", { kind: "good" });
    } catch (e) {
      st = await api("profile").catch(() => st);
      toast(e.message, { kind: "bad", timeout: 10000 });
    }
    busy = false; draw();
  }
  const off = on((kind, detail) => {
    if (!box.isConnected && st) { off(); return; }
    if (kind === "profile" && detail && !busy) { st = detail; draw(); }
  });
  api("profile").then((s) => { st = s; draw(); }).catch((e) => mount(box, h("div.muted", e.message)));
  draw();
  return box;
}

// -- sync to a private GitHub repository, for Claude (cloudsync.py) -------------------------

export function syncCard() {
  const box = h("div");
  let st = null, kit = null, busy = false, logsOn = false, profileOn = false, showSteps = false, testError = "";
  let user = "";
  const REPO_NAME = "raidready-sync";
  const post = async (body) => {
    try { st = await api("sync", { method: "POST", body }); draw(); return true; }
    catch (e) { toast(e.message, { kind: "bad", timeout: 10000 }); return false; }
  };
  const repoUrl = () => `https://github.com/new?name=${REPO_NAME}&visibility=private&description=${encodeURIComponent("RaidReady sync for Claude")}`;
  const tokenUrl = () => "https://github.com/settings/personal-access-tokens/new?" + new URLSearchParams({
    name: "RaidReady sync", description: `Lets RaidReady update ${REPO_NAME}`, target_name: user, expires_in: "365", contents: "write",
  }).toString();
  const step = (n, done, title, ...body) => h("div.wiz-step" + (done ? ".done" : ""),
    h("div.wiz-num", done ? icon("check", 14) : String(n)),
    h("div.grow", h("div.wiz-title", title), done ? null : h("div.wiz-body", ...body)));

  async function turnOnLogs() {
    try {
      if (!logsOn) await api("gamelog", { method: "POST", body: { enabled: true } });
      if (!profileOn) await api("profile", { method: "POST", body: { enabled: true } });
      api("profile/refresh", { method: "POST", body: {} }).catch(() => {});
      toast("Game log reader and profile are on.", { kind: "good" });
    } catch (e) { toast(e.message, { kind: "bad" }); }
    load();
  }
  async function testAndTurnOn() {
    busy = true; testError = ""; draw();
    try {
      await api("sync/test", { method: "POST", body: {} });
      st = await api("sync", { method: "POST", body: { enabled: true } });
      st = await api("sync/now", { method: "POST", body: {} });
      toast("All set: RaidReady synced to GitHub and will keep it up to date.", { kind: "good", timeout: 8000 });
    } catch (e) { testError = e.message; st = await api("sync").catch(() => st); }
    busy = false; draw();
  }
  function question() {
    return `Read my private GitHub repo ${st.repo || "your-name/" + REPO_NAME} (start with raidready.md, and look at the newest pictures in loadouts/) and tell me what I should run next.`;
  }

  function steps() {
    const userInput = h("input", { type: "text", placeholder: "your GitHub username", value: user, spellcheck: "false", style: { width: "200px" },
      oninput: (e) => { user = e.target.value.trim(); } });
    const tokenInput = h("input", { type: "password", placeholder: "paste the token here (github_pat_…)", autocomplete: "off", spellcheck: "false", style: { width: "300px" } });
    const linkBtn = (label, url) => button(label, () => {
      if (!user) { toast("Type your GitHub username first (step 2).", { kind: "warn" }); return; }
      window.open(url(), "_blank", "noopener");
    }, { kind: "primary small", iconName: "external" });
    const last = st.last;
    return h("div.wiz",
      step(1, logsOn && profileOn, "Turn on the game log reader and your tarkov.dev profile",
        h("div.muted.small", "So RaidReady knows when a raid ends or a quest is done, and can read your kit. This sends your account id to tarkov.dev."),
        button("Turn both on", turnOnLogs, { kind: "primary small", iconName: "check" })),
      step(2, !!st.repo, "Make a private repository on GitHub",
        h("div.muted.small", "Type your GitHub username, open GitHub (the name and Private are already filled in), press ",
          h("strong", "Create repository"), ", then come back and press I made it."),
        h("div.toolbar", userInput, linkBtn("Open GitHub", repoUrl),
          button("I made it", () => {
            if (!user) { toast("Type your GitHub username first.", { kind: "warn" }); return; }
            post({ repo: `${user}/${REPO_NAME}` });
          }, { kind: "small" }))),
      step(3, !!st.token, "Make a token so RaidReady can write to it",
        h("div.muted.small", "Open the token page (name, expiry and permission are filled in). Only one thing to pick: ",
          h("strong", "Repository access → Only select repositories → " + REPO_NAME), ". Then press ", h("strong", "Generate token"),
          ", copy it, and paste it here. It's stored encrypted for your Windows account."),
        h("div.toolbar", linkBtn("Open the token page", tokenUrl)),
        h("div.toolbar", tokenInput,
          button("Save token", () => post({ token: tokenInput.value }).then((ok) => ok && toast("Token saved.", { kind: "good" })), { kind: "small" }))),
      step(4, st.enabled && last?.ok, "Test it and turn on sync",
        h("div.muted.small", "Checks the repository is private and the token can write to it, then sends your first sync."),
        testError || (last && !last.ok) ? h("div.note.warn", icon("alert", 16), h("div", testError || last.message)) : null,
        button(busy ? "Working…" : "Test and turn on", testAndTurnOn, { kind: "primary small", iconName: "upload", disabled: busy || !st.repo || !st.token })),
      step(5, false, "Ask Claude",
        h("div.muted.small", "In Claude, connect GitHub (Settings → Connectors) and let it see ", h("strong", REPO_NAME),
          ". Then ask in any chat, on your phone too:"),
        h("div.wiz-quote", question()),
        button("Copy the question", async () => {
          try { await navigator.clipboard.writeText(question()); toast("Copied.", { kind: "good" }); }
          catch { toast("Couldn't copy: select the text and copy it.", { kind: "warn" }); }
        }, { kind: "small" })));
  }

  const draw = () => {
    if (!st) { mount(box, h("div.muted", "Loading…")); return; }
    if (!user && st.repo) user = st.repo.split("/")[0];
    const keep = h("input", { type: "number", min: 10, max: 2000, value: st.keepShots, style: { width: "80px" },
      onchange: (e) => post({ keepShots: Number(e.target.value) || 200 }) });
    const last = st.last;
    const ready = st.repo && st.token;
    const setUp = logsOn && profileOn && ready && st.enabled && last?.ok;
    mount(box,
      h("div.muted.small", { style: { marginBottom: "8px" } },
        "Lets Claude see your progress, usual kit and loadout screenshots from any chat, on your phone too. ",
        "RaidReady writes them to a private GitHub repository of yours after each raid and finished quest. No Claude API key, and Claude doesn't need to be open on this PC."),
      setUp && !showSteps
        ? h("div.toolbar", h("span.small.up", icon("check", 14), " Set up and syncing"),
          button("Show the setup steps", () => { showSteps = true; draw(); }, { kind: "ghost small" }))
        : steps(),
      ready ? h("div", { style: { marginTop: "12px" } },
        row("Sync automatically", "After each raid, each finished quest, a new kit snapshot and each loadout screenshot.",
          toggle("", st.enabled, (v) => post({ enabled: v }))),
        row("Loadout screenshots to keep", `Ctrl+Alt+L on your gear screen saves one. Older ones are deleted here and on GitHub. ${st.shots} saved now.`, keep),
        h("div.toolbar", { style: { marginTop: "8px" } },
          button(busy || st.running ? "Syncing…" : "Sync now", async () => {
            busy = true; draw();
            try { st = await api("sync/now", { method: "POST", body: {} }); toast(st.last?.message || "Synced.", { kind: "good" }); }
            catch (e) { toast(e.message, { kind: "bad", timeout: 12000 }); st = await api("sync").catch(() => st); }
            busy = false; draw();
          }, { kind: "small", iconName: "upload", disabled: busy || st.running }),
          st.url ? ext(st.url, "Open on GitHub", "small") : null,
          button("Start over", () => {
            if (confirm("Remove the saved repository and token? (Nothing on GitHub is deleted.)")) post({ repo: "", token: "", enabled: false });
          }, { kind: "ghost small" })),
        last?.time ? h("div.small" + (last.ok ? ".up" : ".down"), { style: { marginTop: "6px" } },
          `Last sync ${fmt.ago(last.time * 1000)}${last.reason ? ` (${last.reason})` : ""}: ${last.message}`) : null) : null,
      kit ? kitBox(kit) : null);
  };
  function kitBox(k) {
    const lines = (k.lines || []).filter((l) => l && !l.startsWith("## ") && !l.startsWith("- Loadout screenshots"));
    const src = (s) => `/api/loadouts/${encodeURIComponent(s.file)}?token=${encodeURIComponent(TOKEN)}`;
    const none = h("div.muted.small", { style: { marginTop: "10px" } }, "No kit history yet: it fills in as RaidReady reads your tarkov.dev profile after raids.");
    return h("div", { style: { marginTop: "10px" } },
      h("div.setting-title", "Your usual kit"),
      lines.length ? null : none,
      h("div.small", lines.map((l) => l.startsWith("### ")
        ? h("div", { style: { fontWeight: "600", marginTop: "8px" } }, l.slice(4))
        : h("div", l.replace(/^_|_$/g, "").replace(/^\s{2,}- /, "\u00a0\u00a0\u00a0◦ ").replace(/^- /, "• ")))),
      k.shots?.length ? h("div", { style: { display: "flex", gap: "6px", flexWrap: "wrap", marginTop: "8px" } },
        k.shots.slice(-6).reverse().map((s) => h("a", { href: src(s), target: "_blank", title: `${s.file}${s.map ? " · " + s.map : ""}` },
          h("img", { src: src(s), loading: "lazy", alt: s.file, style: { width: "120px", borderRadius: "4px" } })))) : null);
  }
  async function load() {
    try { st = await api("sync"); } catch (e) { mount(box, h("div.muted", e.message)); return; }
    const [logs, prof] = await Promise.all([api("gamelog").catch(() => null), api("profile").catch(() => null)]);
    logsOn = !!logs?.enabled; profileOn = !!prof?.enabled;
    kit = await api("kits").catch(() => null);
    draw();
  }
  const off = on((kind, detail) => {
    if (st && !box.isConnected) { off(); return; }  // the settings page was closed
    if (kind === "sync" && detail) { st = detail; draw(); }
    if (kind === "profile") api("kits").then((k) => { kit = k; draw(); }).catch(() => {});
  });
  load();
  return box;
}
