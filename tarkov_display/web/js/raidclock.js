// How long the raid you're in has left, from when the game's log says it started.

import { fmt, h, icon, mount } from "./lib.js";
import { store } from "./store.js";

// {text, kind, title} or null. A Scav joins a raid that's already running and
// the logs don't say how far in, so it counts up instead.
export function raidTime(raid = store.state?.raid, now = Date.now() / 1000) {
  if (!raid) return null;
  const name = raid.name || "raid";
  if (!raid.started) return { text: `Loading into ${name}`, kind: "", title: "The clock starts when the raid does" };
  const gone = Math.max(0, now - raid.started);
  if (raid.scav || !raid.minutes) {
    return { text: `${name}: in for ${fmt.countdown(gone * 1000 + 1000)}`, kind: "", title: raid.scav ? "A Scav joins a raid that's already running, and Tarkov's logs don't say how much time is left" : "" };
  }
  const left = raid.minutes * 60 - gone;
  return { text: left > 0 ? `${name}: ${fmt.countdown(left * 1000)} left` : `${name}: time's up`,
    kind: left <= 300 ? "bad" : left <= 600 ? "warn" : "on", title: `Raids on ${name} last ${raid.minutes} minutes` };
}

// Fills a chip with it (hidden outside raids). Call it every second.
export function drawRaidClock(el) {
  const t = raidTime();
  el.style.display = t ? "" : "none";
  if (!t) return;
  el.className = `chip-status raid-clock ${t.kind}`;
  el.title = t.title;
  mount(el, icon("raid", 14), h("span", t.text));
}
