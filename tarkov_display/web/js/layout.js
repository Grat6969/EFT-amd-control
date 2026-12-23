// What this window shows: the pages in the sidebar, the page it opens on, the
// cards on Home and the maps that are listed. Picked in Settings → Layout and
// kept in this browser, like the other choices about how things are shown.

import { local } from "./lib.js";
import { emit } from "./store.js";

export const NAV = [
  ["Overview", [["home", "Home", "home"], ["advisor", "Ask Claude", "spark"]]],
  ["Market", [["items", "Prices", "items"], ["pricewatch", "Price watch", "trend"], ["barters", "Barters", "barters"], ["crafts", "Crafts", "crafts"], ["ammo", "Ammo", "ammo"]]],
  ["Progress", [["quests", "Quests", "quests"], ["story", "Story", "book"], ["raid", "Raid plan", "raid"], ["hideout", "Hideout", "hideout"], ["needed", "Needed items", "needed"], ["achievements", "Achievements", "achievements"]]],
  ["World", [["maps", "Maps", "maps"], ["keys", "Keys", "key"], ["bosses", "Bosses", "bosses"], ["traders", "Traders", "traders"]]],
  ["App", [["display", "Display", "display"], ["settings", "Settings", "settings"]]],
];
export const PAGES = NAV.flatMap(([, pages]) => pages);
export const ALWAYS = "settings";  // never hidden: it's where hidden pages come back

export const HOME_CARDS = [
  ["status", "Game servers"], ["traders", "Trader resets"], ["goons", "Goons last seen"],
  ["progress", "Your progress"], ["display", "Display"], ["wipe", "Wipe"],
  ["scans", "Recent price checks"], ["events", "Game events"], ["value", "Best value per slot"],
];

// kind: "pages", "home" or "maps". What's kept is what you hid, so anything new shows up by itself.
export function hidden(kind) {
  const ids = local.get(`layout.hide.${kind}`, []);
  return new Set(Array.isArray(ids) ? ids : []);
}

export function setShown(kind, id, shown) {
  const ids = hidden(kind);
  if (shown) ids.delete(id); else ids.add(id);
  local.set(`layout.hide.${kind}`, [...ids]);
  emit("layout", kind);
}

// The maps to list, in the order given. `keep(map)`: maps to list whatever you
// hid (the one that's open, one with your pinned quests).
export function listedMaps(maps, keep = () => false) {
  const off = hidden("maps");
  const some = maps.filter((m) => !off.has(m.normalizedName) || keep(m));
  return some.length ? some : maps;
}

// The page to open on: one you picked, or "last" for the one you had open.
export const START_LAST = "last";
const isPage = (name) => PAGES.some(([id]) => id === name);
export function startChoice() {
  const v = local.get("layout.start", "home");
  return v === START_LAST || isPage(v) ? v : "home";
}
export function startPage() {
  const v = startChoice();
  const page = v === START_LAST ? local.get("layout.last", "home") : v;
  return isPage(page) ? page : "home";
}
export const setStart = (v) => local.set("layout.start", v);
export const noteOpened = (name) => local.set("layout.last", name);

export const compactMaps = () => local.get("layout.compactMaps", false) === true;
export const setCompactMaps = (on) => { local.set("layout.compactMaps", !!on); emit("layout", "maps"); };
