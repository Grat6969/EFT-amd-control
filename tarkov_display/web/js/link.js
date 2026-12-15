// Game log reader and TarkovTracker: settings cards, event list, notifications.

import { api, badge, button, ext, fmt, h, icon, mount, segmented, toast, toggle, TOKEN } from "./lib.js";
import { emit, on, store } from "./store.js";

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
  if (e.kind === "matching") {
    if (e.kit) {
      const lines = e.kit.lines?.length ? e.kit.lines.join(" · ") : "nothing special to bring";
      toast(`Pack check for ${e.name}: ${lines}`, { timeout: 20000, actionLabel: "Raid plan", action: () => { location.hash = "#/raid"; } });
    }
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
      store.state = { ...(store.state || {}), raid: Object.fromEntries(["map", "name", "normalizedName", "mapId", "raidId", "time"].map((k) => [k, e[k] ?? null])) };
      emit("state");
    }
    const target = e.normalizedName ? `#/maps/${e.normalizedName}` : null;
    if (e.autoMap && target) location.hash = target;
    toast(d.text, target && !e.autoMap ? { action: () => { location.hash = target; }, actionLabel: "Map" } : {});
    return;
  }
  toast(d.sub ? `${d.text} (${d.sub})` : d.text, { kind: d.kind || "" });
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
        toggle("", st.screenshots, (v) => api("gamelog", { method: "POST", body: { screenshots: v } }).then(() => toast(v ? "Watching " + st.screenshotFolder : "Stopped.", { kind: "good" })))),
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
          title: "Opens your page on tarkov.dev so it fetches a fresh profile, then reads it 30 seconds later" })),
      h("div.muted.small", "tarkov.dev only fetches a new copy of your profile when your page is opened on its site. ",
        "\"Update via tarkov.dev\" opens it in your browser, then reads the fresh copy 30 seconds later."),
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
      setTimeout(refresh, 30000);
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
  api("profile").then((s) => { st = s; draw(); }).catch((e) => mount(box, h("div.muted", e.message)));
  draw();
  return box;
}

// -- sync to a private GitHub repository, for Claude (cloudsync.py) -------------------------

export function syncCard() {
  const box = h("div");
  let st = null, kit = null, busy = false;
  const post = async (body) => {
    try { st = await api("sync", { method: "POST", body }); draw(); return true; }
    catch (e) { toast(e.message, { kind: "bad", timeout: 10000 }); return false; }
  };
  const draw = () => {
    if (!st) { mount(box, h("div.muted", "Loading…")); return; }
    const repo = h("input", { type: "text", placeholder: "your-name/raidready-sync", value: st.repo || "", spellcheck: "false", style: { width: "240px" } });
    const token = h("input", { type: "password", placeholder: "github_pat_…", autocomplete: "off", spellcheck: "false", style: { width: "240px" } });
    const keep = h("input", { type: "number", min: 10, max: 2000, value: st.keepShots, style: { width: "80px" },
      onchange: (e) => post({ keepShots: Number(e.target.value) || 200 }) });
    const last = st.last;
    const ready = st.repo && st.token;
    mount(box,
      h("div.muted.small", { style: { marginBottom: "8px" } },
        "Writes your progress, usual kit and loadout screenshots to a private GitHub repository of yours after raids and finished quests. ",
        "In a Claude chat with GitHub connected, Claude reads it before answering, from your phone too. No Claude API key, and Claude doesn't need to be open on this PC."),
      row("Repository", "A private repository just for this. Make an empty one on GitHub first.",
        h("div", { style: { display: "flex", gap: "6px" } }, repo,
          button("Save", () => post({ repo: repo.value }).then((ok) => ok && toast("Repository saved.", { kind: "good" })), { kind: "small" }))),
      row("GitHub token", st.token ? h("span", "Saved: ", h("code", st.token), " (stored encrypted for your Windows account)") : "Not set",
        h("div", { style: { display: "flex", gap: "6px" } }, token,
          button("Save", () => post({ token: token.value }).then((ok) => ok && toast("Token saved.", { kind: "good" })), { kind: "small" }),
          st.token ? button("Remove", () => post({ token: "" }), { kind: "ghost small" }) : null)),
      row("Sync automatically", "After each raid, each finished quest, a new kit snapshot and each loadout screenshot.",
        toggle("", st.enabled, (v) => post({ enabled: v }))),
      row("Loadout screenshots to keep", `Ctrl+Alt+L on your gear screen saves one. Older ones are deleted here and on GitHub. ${st.shots} saved now.`, keep),
      h("div.toolbar", { style: { marginTop: "8px" } },
        button("Test", async () => {
          try { const r = await api("sync/test", { method: "POST", body: {} }); toast(r.message, { kind: "good" }); }
          catch (e) { toast(e.message, { kind: "bad", timeout: 12000 }); }
        }, { kind: "ghost small", disabled: !ready }),
        button(busy || st.running ? "Syncing…" : "Sync now", async () => {
          busy = true; draw();
          try { st = await api("sync/now", { method: "POST", body: {} }); toast(st.last?.message || "Synced.", { kind: "good" }); }
          catch (e) { toast(e.message, { kind: "bad", timeout: 12000 }); st = await api("sync").catch(() => st); }
          busy = false; draw();
        }, { kind: "primary small", iconName: "upload", disabled: !ready || busy || st.running }),
        st.url ? ext(st.url, "Open on GitHub", "small") : null),
      last?.time ? h("div.small" + (last.ok ? ".up" : ".down"), { style: { marginTop: "6px" } },
        `Last sync ${fmt.ago(last.time * 1000)}${last.reason ? ` (${last.reason})` : ""}: ${last.message}`) : null,
      kit ? kitBox(kit) : null,
      h("details", { style: { marginTop: "10px" } }, h("summary", "How to set it up (5 minutes)"),
        h("ol.small",
          h("li", "On GitHub, ", ext("https://github.com/new", "make a new repository"), ", e.g. raidready-sync. Set it to ", h("strong", "Private"), "."),
          h("li", ext("https://github.com/settings/personal-access-tokens/new", "Make a fine-grained token"), ": Repository access → Only select repositories → that one. ",
            "Permissions → Repository → Contents: ", h("strong", "Read and write"), ". Pick an expiry (up to a year), then generate and copy it."),
          h("li", "Paste the repository name and the token above, press Test, then turn on Sync automatically."),
          h("li", "In Claude, connect GitHub and ask away: \"read my raidready-sync repo, what should I run next?\""))));
  };
  function kitBox(k) {
    const lines = (k.lines || []).filter((l) => l && !l.startsWith("## ") && !l.startsWith("- Loadout screenshots"));
    const src = (s) => `/api/loadouts/${encodeURIComponent(s.file)}?token=${encodeURIComponent(TOKEN)}`;
    const none = h("div.muted.small", { style: { marginTop: "10px" } }, "No kit history yet: it fills in as RaidReady reads your tarkov.dev profile after raids.");
    return h("div", { style: { marginTop: "10px" } },
      h("div.setting-title", "Your usual kit"),
      lines.length ? null : none,
      h("div.small", lines.map((l) => h("div", l.replace(/^_|_$/g, "").replace(/^\s{2,}- /, "\u00a0\u00a0\u00a0◦ ").replace(/^- /, "• ")))),
      k.shots?.length ? h("div", { style: { display: "flex", gap: "6px", flexWrap: "wrap", marginTop: "8px" } },
        k.shots.slice(-6).reverse().map((s) => h("a", { href: src(s), target: "_blank", title: `${s.file}${s.map ? " · " + s.map : ""}` },
          h("img", { src: src(s), loading: "lazy", alt: s.file, style: { width: "120px", borderRadius: "4px" } })))) : null);
  }
  const load = async () => {
    try { st = await api("sync"); } catch (e) { mount(box, h("div.muted", e.message)); return; }
    kit = await api("kits").catch(() => null);
    draw();
  };
  const off = on((kind, detail) => {
    if (st && !box.isConnected) { off(); return; }  // the settings page was closed
    if (kind === "sync" && detail) { st = detail; draw(); }
  });
  load();
  return box;
}
