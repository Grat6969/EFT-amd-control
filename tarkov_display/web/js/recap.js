// After a raid: the quest parts you could have done on that map, to tick in
// one go. Tarkov's logs only say when a whole quest is finished.

import { api, badge, button, h, icon, mount } from "./lib.js";
import { isInRaid, objectiveDone, objectiveMapIds, objectiveProgress, objs, onMap, progressControl } from "./questinfo.js";
import { dataset, forFaction, on, peek, store } from "./store.js";

const ONE_RAID = /\bin (one|a single) raid\b/i;

let panel = null;       // the open list
let shown = new Set();  // parts that were open when the list was: they stay on it once ticked
let last = "";          // the raids it was last opened for

const recaps = () => store.state?.recaps || [];
const key = (r) => [r.mapId, r.raidId, r.time].join("|");
// Parts you took a screenshot at, ticked or not.
const spotsSeen = (recap) => new Set([...(recap.ticked || []), ...(recap.unsure || [])]);

// The quests you're on, taken in game or pinned, with parts to do in a raid
// on the recap's map: first where you took a screenshot, then the ones that
// can only be done there.
export function recapQuests(recap, tasks, keep = shown) {
  const p = store.progress || {};
  const finished = new Set([...(p.tasks || []), ...(p.failed || [])]);
  const mine = new Set([...(p.accepted || []), ...(p.pinned || [])]);
  const here = spotsSeen(recap);
  const out = [];
  for (const t of tasks || []) {
    if (!mine.has(t.id) || finished.has(t.id) || !forFaction(t, p.faction)) continue;
    const parts = objs(t.objectives).filter((o) => o.id && isInRaid(o) && onMap(o, recap.mapId)
      && (!objectiveDone(o) || here.has(o.id) || keep.has(o.id)));
    if (parts.length) out.push({ task: t, parts });
  }
  const rank = (q) => (q.parts.some((o) => here.has(o.id)) ? 0 : q.parts.some((o) => objectiveMapIds(o).length) ? 1 : 2);
  return out.sort((a, b) => rank(a) - rank(b) || a.task.name.localeCompare(b.task.name));
}

function questView({ task, parts }, recap) {
  const here = spotsSeen(recap);
  const needed = objs(task.objectives).filter((o) => !o.optional);
  const oneRaid = needed.filter((o) => ONE_RAID.test(o.description || ""));
  const begun = oneRaid.some((o) => objectiveProgress(o)) && !oneRaid.every(objectiveDone);
  return h("div.recap-quest",
    h("div.recap-name", task.name, h("span.muted.small", ` ${task.trader?.name || ""}`),
      needed.every(objectiveDone) ? badge("Ready to hand in", "good") : null),
    h("ul.obj-list", parts.map((o) => h("li.obj" + (objectiveDone(o) ? ".done" : ""),
      progressControl(o),
      h("div.obj-main", h("div.obj-text", o.description || o.type, o.optional ? h("span.muted", " (optional)") : null),
        !here.has(o.id) ? null : objectiveProgress(o) && (recap.ticked || []).includes(o.id) ? h("div.muted.small", "Ticked from your screenshot")
          : h("div.small.recap-here", "You took a screenshot here"))))),
    begun ? h("div.muted.small", "This one has to be done in one raid: if it isn't, its ticks start over with your next raid.") : null);
}

async function draw() {
  const list = recaps();
  if (!list.length) { close(); return; }
  const tasks = peek("tasks") || await dataset("tasks").catch(() => null);
  if (!tasks) return;
  const sections = list.map((r) => [r, recapQuests(r, tasks)]).filter(([, quests]) => quests.length);
  if (!sections.length) { finish(); return; }  // nothing you could have done there
  for (const [, quests] of sections) for (const q of quests) for (const o of q.parts) shown.add(o.id);
  if (!panel) panel = document.body.appendChild(h("aside.recap", { "aria-label": "What did you finish?" }));
  const scroll = panel.querySelector(".recap-body")?.scrollTop || 0;
  mount(panel,
    h("header.recap-head",
      h("div.grow", h("h3", sections.length > 1 ? "What did you finish?" : `What did you finish on ${sections[0][0].name}?`),
        h("div.muted.small", "Tarkov's logs don't say when one part of a quest is done.")),
      h("button.toast-x", { type: "button", title: "Later: the button at the top brings it back", onclick: close }, icon("x", 16))),
    h("div.recap-body", sections.map(([r, quests]) => [
      sections.length > 1 ? h("div.section-title", r.name) : null,
      quests.map((q) => questView(q, r))])),
    h("footer.recap-foot",
      h("div.muted.small", list[0].screenshots ? "Tarkov's screenshot key ticks a part where you did it, during the raid."
        : ["RaidReady can tick parts during the raid, from screenshots: turn that on in ", h("a", { href: "#/settings" }, "Settings"), "."]),
      button("Done", finish, { kind: "primary", iconName: "check" })));
  panel.querySelector(".recap-body").scrollTop = scroll;
}

function close() {
  panel?.remove();
  panel = null;
}

function finish() {
  close();
  shown = new Set();
  store.state = { ...store.state, recaps: [] };
  api("recap/done", { method: "POST", body: {} }).catch(() => {});
}

export function openRecap() { draw(); }

// A chip for the top bar, while there's a raid to go through and you're not in the next one.
export function drawRecapChip(el) {
  const waiting = recaps().length && !store.state?.raid && !panel;
  el.style.display = waiting ? "" : "none";
  if (waiting) mount(el, icon("needed", 14), h("span", "What did you finish?"));
}

export function startRecap() {
  on((kind) => {
    if (kind === "state") {
      if (store.state?.raid) { close(); return; }  // the next raid's map matters more now
      const now = recaps().map(key).join(",");
      if (now === last) return;
      last = now;
      if (now) { shown = new Set(); draw(); } else close();
    } else if (kind === "progress" && panel) draw();
  });
}
