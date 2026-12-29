# RaidReady

**A free companion for Escape from Tarkov on Windows, with all its code on GitHub.** Pin the quests
you're doing this raid and see what to bring and where to go, check any item's price
with one hotkey, follow every quest without opening the wiki, and get a clearer picture
in dark areas on AMD cards.

**[Download RaidReady for Windows](https://github.com/Grat6969/EFT-amd-control/releases/latest/download/RaidReadySetup.exe)**: run
the installer and start RaidReady from the Start menu. Nothing else to install.

![RaidReady: raid plan, quest how and where, price check hotkey, AMD display boost](docs/raidready-card.png)

- **Raid plan**: a map can have 15 open quests when you only mean to do three. Pin those,
  pick the map, and RaidReady lists the keys and items to take, what to look for, and how
  and where to do each objective, with a tick box for each.
- **Price check in game**: hover over an item and press `Ctrl+Alt+P` for its flea price,
  best trader, price per slot, and whether your quests or hideout still need it. Or turn
  on **hover price check** and the price pops up just by resting the mouse on an item.
- **Price watch**: items whose lowest flea offer is 50% or more below their 7-day average
  (worth buying) or above it (worth selling), checked after every price update, with a
  note in the app when an item joins a list.
- **Your own map markers**: right-click a map to drop a marker with a note (loot spots,
  key doors, good angles). Pop the map out into its own window to keep it on a second
  screen. With the game log reader on, it switches to the map you load into.
- **Everything from [tarkov.dev](https://tarkov.dev)** in one window: live flea and
  trader prices, quests, hideout, barters, crafts, ammo, maps, bosses, traders,
  achievements, server status and goon sightings.
- **Your progress**: tick off quests and hideout levels and the app works out what's
  available next and every item you still need (and what it costs to buy). Optionally
  let it **follow Tarkov's own log files** to tick quests off as you finish them, and
  **import your progress from TarkovTracker**.
- **Automatic AMD display settings** while Tarkov is focused (saturation, brightness,
  contrast, gamma), with an optional boost in dark areas.
- **PvP and PvE**, and **one-click updates** from inside the app.

It never touches the game's memory or process and never changes the game's files. See
[Is it safe?](#is-it-safe)

RaidReady is a fan-made tool. It isn't made or endorsed by Battlestate Games or tarkov.dev.

## Install

1. Download **[RaidReadySetup.exe](https://github.com/Grat6969/EFT-amd-control/releases/latest/download/RaidReadySetup.exe)**
   and run it. It installs to your own user folder (no admin needed) and adds a Start menu
   shortcut.
2. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
   The installer isn't signed by a company yet, but every line of RaidReady is in this
   repository, and it comes with its own copy of Python (the official one from python.org),
   so there's nothing else to install.
3. Start **RaidReady** from the Start menu. The app opens in its own window.

<details>
<summary>Prefer a portable copy (no installer)?</summary>

1. Download **[RaidReady-windows.zip](https://github.com/Grat6969/EFT-amd-control/releases/latest/download/RaidReady-windows.zip)**.
2. Right-click the zip, choose **Properties**, tick **Unblock** and press OK, then unzip it
   somewhere you can write to, such as Documents (not Program Files).
3. Double-click `run.bat` in the RaidReady folder.

It's the same app as the installer, just in a folder you can move or delete yourself.

</details>

<details>
<summary>Install with your own Python instead</summary>

1. Install Python 3.9 or newer from [python.org](https://www.python.org/downloads/)
   (ticking "Add python.exe to PATH" is a good idea; the scripts also find Python
   through the `py` launcher the installer adds).
2. Download this repository as a ZIP (**Code → Download ZIP**) and unzip it anywhere.
3. Double-click `install.bat` once (installs Windows' text recognition for the price check).
4. Double-click `run.bat`.

</details>

The window is a local page shown by Microsoft Edge (which comes with Windows) in
"app" mode, so it has no tabs or address bar. Closing it quits the app and puts
your display settings back to normal, unless you turn on **Settings → Keep running
after closing the window**. Running `run.bat` again while the app is open just
opens another window.

## Updating

- **In the app:** a gold "Update" button appears at the bottom of the sidebar when a
  new version is out. Click it (or go to **Settings → Updates**), then **Update &
  restart**: the app downloads the new version, installs it and restarts itself. This
  works whether you used the installer or the portable zip.
- **Without the app:** close it and either run the latest `RaidReadySetup.exe` over the
  top, or double-click `update.bat` in the app folder.

Updates replace the app's code only. Your settings, display profiles and progress are
stored in `%APPDATA%\TarkovDisplay` and are kept.

## What's in it

| Page | What you get |
|------|--------------|
| **Home** | Game server status, trader restock timers, where the Goons were last seen, wipe day, your progress, best value per slot |
| **Prices** | Every item with flea average, lowest listing, 48h change, best trader, price per slot, and whether your open quests or hideout need it. Click any item for details |
| **Price watch** | Items 50% or more below their 7-day average (cheap now) or above it (selling high), with the saving, best trader, value after the flea fee, and whether your quests or hideout need them. Choose the percentage and a minimum price |
| **Item details** | All sell and buy offers (trader levels, limits, quest locks), 7-day price chart, flea fee calculator, where it's needed, barters and crafts that make or use it |
| **Barters** | Every trader barter with cost, value and profit at today's prices |
| **Crafts** | Hideout crafts ranked by profit per hour; filter to stations you've built |
| **Ammo** | Damage vs penetration chart per caliber, full stats, a rough armor-class guide, prices |
| **Ask Claude** | Saves your progress (open quests by map, keys, hideout, recent raids, flea sales, your kit and goal) to one file you drop into a Claude chat for a "what next" plan. See [Ask Claude](#ask-claude) |
| **Quests** | All quests with objectives, rewards and prerequisites, and how and where to do each objective. Filter by available / locked / done / pinned, trader, map, Kappa or Lightkeeper. Pin quests for your next raid. Marking a quest done also marks every quest before it (with Undo). Quests tarkov.dev hasn't added yet are filled in, and PvP Season ones have a **Season** switch |
| **Story** | The 1.0 story chapters (Tour, Falling Skies, The Ticket and the seven investigations) step by step, with maps and what each step needs. Tick steps off and note your choices; it all goes into the Ask Claude export |
| **Raid plan** | The quests you pinned, for the map you're going to: keys and items to take, what to look for, each objective's how and where with a tick box or counter, and other quests you could do on that map |
| **Hideout** | Set each station's level; see what the next upgrade (or all of them) needs and the cost to finish |
| **Needed items** | Everything your unfinished quests and hideout still need, found-in-raid counts, a "have" counter for each item, and the cost to buy the rest |
| **Achievements** | All achievements with rarity and how many players have them; tick off yours |
| **Maps** | Extracts (red ring = an open quest needs it, e.g. Information Source's car exits), transits, locked doors, PMC spawns and BTR stops as switchable layers, with the names you pick (or none) written next to them; a marker for every quest's objectives on its map, named and coloured per quest (see [Quest markers](#quest-markers)), zoomable 2D/3D map images, your own markers and notes (right-click to add, drag to move, **Pop out** for a separate window), bosses with spawn chances, extracts by faction, every locked door with its key's price and whether a quest needs it, transits and hazards |
| **Keys** | The keys for a map, best first: marked rooms, keys your open quests need, then by the loot near each door (safes, weapon boxes, valuable loose loot spawns) down to doors with little behind them, with prices. Tick the keys you have, add one you just found by name, or read them off a screenshot of your key tool (see [Keys](#keys)). **My keys** lists yours and the maps they open |
| **Bosses** | Health per body part, where and how often they spawn, escorts, likely gear |
| **Traders** | Your loyalty level and reputation with each trader (so quests you can't take yet stay locked), a Road to Lightkeeper checklist, restock countdowns, loyalty level requirements, everything each trader sells |
| **Display** | Display profiles, auto-boost and price-check settings |
| **Settings** | PvP / PvE, your level and faction, flea fee settings, layout (see [Make it yours](#make-it-yours)), game log reader, TarkovTracker, data refresh, updates, backup and restore |

The top bar shows Tarkov's in-game time for both raid times (left / right), blue at
night (21:00-06:00). Factory and The Lab have fixed times.

Progress is saved on your PC, separately for PvP and PvE. **Settings → Backup** exports
it to a file.

## Keys

**Keys** ranks a map's keys: marked rooms first, then keys your open quests need, then by
what's near each door, down to doors with little behind them. "Near the door" comes from
tarkov.dev's map data: the loot containers and loose loot spawns within about 9 metres of
the door, on the same floor. The data doesn't say which room a container is in, so it can
take in a corridor or the room next door; treat it as a guide.

Tick the keys you have. To add several at once, open your key tool or keycase in game so the
key labels show, press Print Screen (Tarkov saves the screenshot), then press **Read my
newest Tarkov screenshot**. You can also choose a picture, paste a snip (`Win+Shift+S`,
then `Ctrl+V`) or drop one on the page. The labels are read with the same text recognition
as the price check, and you untick any it got wrong before adding. A one-off key: type its
name under **Add a key you found**.

## Raid plan

A map can have 15 open quests when you only mean to do three of them this raid.

1. On **Quests**, press the pin button on the quests you're going for (the **Pinned**
   filter shows them).
2. Open **Raid plan** and pick the map you're going to. It shows only the pinned quests
   with something to do on that map (or on any map), and:
   - **Take with you**: keys, markers, items to place or use, and the weapon or gear an
     objective asks for.
   - **Look for in raid**: quest items and found-in-raid items.
   - Each objective spelled out: what to kill, find, place or mark; the map and area; the
     key it needs; time of day, range, weapon, gear you must or mustn't wear; how you must
     extract. **Show the spot on tarkov.dev's map** opens tarkov.dev's interactive map
     with the place highlighted.
   - Other quests you could do on the same map, with a **Pin** button.
3. Tick objectives off as you go (kills and similar have a counter). **Done** finishes the
   quest (with Undo); finished quests drop off the plan by themselves.

The same how-and-where details are on every quest on the **Quests** page. With the game log
reader on, loading into a raid opens that map with markers for your raid plan's quests only
(see below).

## Quest markers

**Maps → Quests** (the first picture of each map) shows a marker for every quest
objective on that map, as tarkov.dev's interactive map has them:

- **Circles** are objectives (places to visit, mark, plant something or kill in); the
  shaded outline around one is the area that counts. **Diamonds** are places a quest
  item can be (some items have several possible spots).
- Each marker is named with its quest, and every quest on the map has its own colour.
  A spot on another floor says which (for example "2nd Floor", "Underground").
- **Names** above the map picks which names are written on it: **Quests**, **Keys**,
  **Extracts** (with transits and BTR stops), **Notes** (on your own markers), any mix of
  them, or **None**. Names never overlap: one with no room shows up when you zoom in.
  Pointing at a marker shows its name either way.
- **Aa** in the map's corner makes names and markers bigger or smaller, and **Quest areas**
  switches the shading off (the quest you click still shows its own).
- Choose which quests to show: **Raid plan** (your pinned quests), **Available now**,
  **Not done** (the default), **All quests** or **Off**. Objectives you've ticked off
  drop off the map.
- Click a marker to see its quest's objective, pin it to your raid plan, or open the
  quest. The list under the map does the same, and zooms to a quest's markers.
  **Show on the map** next to an objective (Quests and Raid plan pages) opens the map
  zoomed to that quest, and the Raid plan's **Show on the map** button shows just your
  pinned quests.
- **In a raid** (with the game log reader on): when you load into a raid, the map opens
  (in the popped-out map window too) and shows **only the quests in your raid plan**.
  When the raid ends it goes back to your usual choice. Pick another filter during a
  raid to see everything.

The markers are placed with tarkov.dev's own numbers for each map (the same arithmetic
their interactive map uses), on their drawing of the map, which is made to the game's
coordinates. The player-made 2D and 3D images don't come with coordinates, so quest
markers are only on the **Quests** picture. Maps tarkov.dev has no drawing of (The Lab,
Labyrinth, Icebreaker) use their satellite-style map tiles instead. tarkov.dev leaves out
a few quest positions that are outside its map area, and so does the app.

## Make it yours

**Settings → Layout** picks what the window shows:

- **Open on**: the page you see when the app starts, or whichever you had open last.
- **Maps page**: **Compact** has small map buttons and one line about the map, so the map
  itself fits in the window. There's a button for it on the Maps page too.
- **Sidebar**, **Home** and **Maps**: hide the pages, cards and maps you don't use. A hidden
  page still opens from the search box (`Ctrl+K`, then type its name), and a hidden map still
  shows up when you load into it or have a quest pinned there.

The map remembers where you were looking until the next raid starts or ends, and the
popped-out map opens where you last had it, and as big. The popups shown in game can be made
bigger or smaller under **Display → Price check → Size of popups in game**.

## Automatic progress (optional)

Both are in **Settings** and are off until you set them up.

### Game log reader

Tarkov writes plain-text log files to the `Logs` folder in its install folder. With
**Read Tarkov's log files** on, the app follows the current session's logs and:

- marks a quest done the moment you finish it (and every quest before it),
- catches up on quests you took, failed or finished while RaidReady was closed,
- shows a **pack check** as soon as you press Ready: what your pinned quests on that map
  need you to bring (keys, markers, items to place), while you can still back out,
- tells PMC and Scav raids apart and, with your Scav cooldown set, counts it down in the top bar,
- opens the map when you load into a raid, with markers for your raid plan's quests
  only, or with nothing pinned the quests you've taken in game (you can turn that off),
- counts down the time left in the raid in the top bar and on the popped-out map (a Scav
  joins a raid that's already running, so there it counts up),
- plays a sound when your raid is about to start while you're in another window, and when
  your Scav is ready (each has a switch),
- lists that map's open quest parts when a PMC raid ends, to tick in one go (see below),
- gets fresh prices from tarkov.dev as soon as a raid ends, so what you brought out shows
  current prices (you can turn that off),
- notes which quests you've accepted or failed in game (Quests page: **Accepted** filter),
- shows flea market sales, and warns you when you've sold something your quests or hideout
  still need,
- tells you when insurance is back, from which map, and how long you have to collect it,
- warns you if Tarkov is in PvE but the app is showing PvP (or the other way round).

### One part of a quest

Tarkov writes to its logs when you start, fail or finish a **whole** quest. It writes
nothing when you finish one part of it (or build in the hideout, or survive a raid), so no
app can read that from them. RaidReady gets at it two other ways:

- **A screenshot on the spot.** Turn on **Settings → Show where you are from your
  screenshots**, then press Tarkov's screenshot key where you've just done something: gone
  to the place, marked it, left an item, picked one up. Your position is in the file's
  name and tarkov.dev knows where each part is done, so RaidReady ticks that part, says so
  in the corner of the screen, and takes its marker off the map. Undo is one click. Only
  quests you've taken in game or pinned count, and it doesn't guess: with two quests' spots
  in the same place it asks which one you did.
- **The list after a raid.** When a PMC raid ends, the window shows the parts you had open
  on that map: kills, finds, extracts and the rest. Tick what you did and press **Done**.
  Close it and the button in the top bar brings it back.

Parts that say "(In one raid)" start over in game if you don't do them all in one raid, so
RaidReady clears those ticks when your next PMC raid starts and some are still missing.

### Finding the logs

The logs folder is found automatically for launcher and Steam installs; if it isn't, paste
the path (for example `C:\Battlestate Games\Escape from Tarkov\Logs`).

**Scan old logs** reads the sessions Tarkov still has on disk and offers to mark the
quests you finished in them as done, together with every quest before them. That can fill
in a lot of your history in one go.

The app only opens these log files to read them. It never reads or changes the game's
memory, process or any other file.

### Claude Desktop

On the **Ask Claude** page, **Add RaidReady to Claude Desktop** registers RaidReady as a
local tool in the Claude Desktop app (it backs up Claude's settings file first). Restart
Claude Desktop and ask it things like "what should I run next?": it reads your quests,
story, keys, hideout, raids, prices and Lightkeeper checklist straight from what RaidReady
has saved on this PC, read-only, even with the RaidReady window closed. Under the hood it
runs `python -m tarkov_display mcp`.

### Sync for Claude (GitHub)

Ask Claude about your next raid from any Claude chat, on your phone too, without exporting
a file, without Claude running on your PC and without a Claude API key. **Settings → Sync
for Claude (GitHub)** writes your state to a **private** GitHub repository of your own
after each raid, each finished quest and each loadout screenshot:

- `raidready.md`: the same file as the Ask Claude export, with your usual kit added.
- `kit-history.json`: every snapshot of the kit on your PMC (see below).
- `loadouts/`: your loadout screenshots, with `loadouts/index.json` giving each one's time
  and the map of the raid you took that kit into.

In a Claude chat with GitHub connected, ask "read my raidready-sync repo, what should I run
next?". Setup takes five minutes: make an empty private repository, make a fine-grained
token for just that repository with **Contents: Read and write**, and paste both in (the
steps are on the card). The token is stored encrypted for your Windows account, RaidReady
won't sync to a public repository, each sync is one commit, and files that haven't changed
aren't sent again.

### Your usual kit and loadout screenshots

Your usual kit is **what you bring into PMC raids**: each weapon with every attachment and
the ammo loaded, plus armor (with plates), rig, helmet, headset and backpack. The game locks
your kit when you press Ready and only writes the raid's results when it ends, so a copy of
your profile that tarkov.dev takes while you're queued or in the raid shows exactly what you
brought, whether you extract or die, and nothing you looted. Copies taken in your stash
aren't counted, and each raid counts once. A kit only counts toward your **usual kit** (main weapon, usual build, ammo,
armor, typical kit value) once you've worn it two raids in a row: the same main weapon and
armor in back-to-back raids (a new scope, ammo or backpack is still the same kit). A raid
where you didn't open tarkov.dev is simply skipped.

**Reminder when you queue.** tarkov.dev only takes a fresh copy of your profile when your
page is opened on its site. When you press Ready, a note (or a line in the pack check) asks
you to open your page any time before the raid ends: your phone works best, or press
`Ctrl+Alt+K` on the PC. RaidReady checks every few minutes until the raid ends and says when
the kit is logged. Scav raids aren't counted. Turn the reminder off under **Settings → Game logs**.

**Kinds of kit, sorted for you.** Each snapshot is sorted by what's on your PMC, with
nothing to tag: **Full kit** (a gun that isn't a bolt-action, plus armor or a plate rig),
**Light kit** (a gun, no armor), **Bolt-action runs** (a bolt-action in either primary
slot, e.g. for Shooter Born in Heaven), **Pistol runs** and melee runs. Your usual kit,
and what Claude bases "what to bring" on, is the Full kit; the others are listed
separately, so a stretch of Mosin raids for a quest doesn't turn into "you usually run a
Mosin". Which guns are bolt-actions and pistols comes from tarkov.dev's item categories.

Press `Ctrl+Alt+L` on your gear screen (or while inspecting your gun) to save a picture of
your loadout. It's kept as a JPEG in RaidReady's settings folder (the newest 200 by default;
older ones are deleted here and on GitHub) and synced so Claude can look at it. Tarkov must
be in Borderless mode; exclusive fullscreen captures as black.

### Where you are (screenshots)

Off by default. When it's on and you press Tarkov's screenshot key in a raid, RaidReady
reads the new file's *name* (the game writes your position into it) and shows a red dot on
the Maps page, and ticks the quest part done there (see [One part of a quest](#one-part-of-a-quest)).
It never presses the key for you and never opens the image.

### Your tarkov.dev profile

tarkov.dev shows every player's public profile. With **Settings → Your tarkov.dev profile**
on, RaidReady reads your account id from Tarkov's logs, fetches your profile (when the app
starts and after each raid, at most every 10 minutes) and uses it to raise your level, set
your faction, tick your achievements and set your Hideout Management skill. The Ask Claude
export gets your raid count, survival rate, kills, skills and the kit on your PMC. It's off by
default because it sends your account id to tarkov.dev.

### Ask Claude

The **Ask Claude** page saves one Markdown file with everything the app knows about where
you are: your level, open quests grouped by map (unfinished objectives only), the keys
those quests use and which ones you have, items you've set aside, each hideout station's
next level, where you are in each story chapter, quests unlocking soon, your recent raids from the game logs (map, queue time,
length, ping, server), recent flea sales, and each map's bosses. Add what you usually take
into raid, your roubles and your goal on the same page.

Drop the file into a chat on claude.ai (with one or two stash screenshots if you like).
The file starts with instructions asking Claude to check current Reddit and wiki advice
and suggest a map, a route, what to bring and what to work on next. Nothing is sent
anywhere by the app and no API key is needed. Files go to `Documents\RaidReady exports`;
the newest 20 are kept.

The logs don't say whether you survived a raid, what you looted or what's in your stash:
Tarkov writes its server's answers to the log without their contents.

### TarkovTracker

If you track progress on [tarkovtracker.org](https://tarkovtracker.org) or
[tarkovtracker.io](https://tarkovtracker.io), create an API token in your account
settings there (allow it to read progress; also to write progress if you want quests sent
back), pick the site in **Settings → TarkovTracker**, paste the token into the PvP or PvE
box and click **Import now**. tarkovtracker.org tokens start with `PVP_` or `PVE_`.

Importing adds finished quests, built hideout levels, your level and faction. It never
removes anything you've ticked off in the app. You can also have it import every time
the app starts, and send quests the game log reader sees you finish back to TarkovTracker.

Tokens are stored encrypted for your Windows account (Windows DPAPI) and are only ever
sent to the TarkovTracker site you chose.

## Price check in game

Rest the mouse on an item in your stash or a container and press `Ctrl+Alt+P`. A small
popup next to the mouse shows the flea price, best trader, price per slot, where to
sell it, and which of **your unfinished** quests or hideout upgrades still need it.
The popup never takes focus from the game.

It reads the name in the game's tooltip with Windows' built-in text recognition and
looks it up in the price list. If you press the keys before the tooltip shows, it
waits for it (up to a little over a second, watching small screenshots around the
mouse; moving the mouse stops it). Run Tarkov in **Borderless** window mode;
exclusive fullscreen hides the popup and gives black screenshots.

How it tells which item you mean: the stash is full of text, since every item has its
short name in its top right corner. The tooltip's full name is the only text just
about the item under the mouse, so that decides. The item's own corner label (always
above and to the right of the mouse, never a neighbour's below or to the left) breaks
ties between names the read can't tell apart, such as a 6 read as an 8 in a key's
name. When it isn't sure, it says so ("Could be Dorm room 206 key or Dorm room 208
key") instead of naming the wrong item. Almost half of all items share their short
name with others (26 items are labelled "FMJ"), so the label alone can't always say.

### Hover price check (no key needed)

Turn it on in **Display → Price check** or with `Ctrl+Alt+H` in game (off by default).
Then just rest the mouse on an item: when its name tooltip shows, the same popup
appears, and it goes away when you move on to the next item.

- It only runs while a Tarkov window is focused and the mouse pointer is showing
  (menus, stash, inventory, traders). The game hides the pointer while you play a raid,
  so nothing pops up mid-fight.
- It waits for the game's name tooltip to **appear** and reads that, plus the item's
  own corner label when the name alone doesn't settle it. Watching what appears after
  the mouse stops tells the tooltip apart from the names printed on the grid. If the
  game was already showing the tooltip, it trusts only a full name. If nothing shows
  for an item, `Ctrl+Alt+P` still works.
- Once the mouse stops, it takes small screenshots around it for up to about a second
  and a half, until the tooltip has appeared, then reads it. It waits about a third of a
  second before the first read (change that under **Wait before checking**). Turn it off
  when you don't need it.
- It uses the same text recognition built into Windows as `Ctrl+Alt+P`, on your PC.
  Nothing is sent anywhere.

If nothing shows up:

- Check **Display → Price check**: it says whether a text reader is installed (if not,
  run `install.bat` and restart the app) and whether another program already uses
  `Ctrl+Alt+P` (overlays such as Discord, Steam, AMD or NVIDIA often do; change it there).
- Use **Borderless** window mode in Tarkov.
- Keep the mouse still on the item until its name tooltip shows.
- For hover price check, **Display → Price check** shows what it's doing, for example
  "waiting for Tarkov to be the focused window". If it keeps saying the pointer is
  hidden while you're in your stash, use `Ctrl+Alt+P` instead.

If it misreads items, turn on **Display → Price check → Save each capture** (captures
go to `%APPDATA%\TarkovDisplay\scans`) or run `python -m tarkov_display scan --debug`.
The capture area can be adjusted in `config.json` under `"scan"`.

## Price watch

**Market → Price watch** keeps two lists:

- **Cheap now**: items whose lowest flea offer is at least 50% below its average over the
  last 7 days: worth buying. When a trader pays more than that offer, the list says so.
- **Selling high**: items whose lowest offer and 24-hour average price are both at least
  50% above their 7-day averages: worth selling if you have one. The list shows what
  you'd get after the flea fee.

You can change the percentage (20% to 80%) and leave out cheap items (**Worth at least**,
10 000 ₽ by default, compared with the 7-day average). With **Watch in the background**
on (the default), it checks after every price update (every 15 minutes, and when a raid
ends with the game log reader on) and pops up a note in the app window when an item
joins a list. Click an item for its 7-day price chart.

How it works: the price list has every item's lowest offer and 24-hour average, but a
7-day average takes the item's price history from tarkov.dev. Rather than download
thousands of histories, RaidReady looks up the items whose price moved a lot (lowest
offer far under the 24-hour average, or a big change over 48 hours), a few dozen per
check, and keeps each 7-day average for hours. A move older than a couple of days has
mostly worked its way into the 7-day average anyway. The lowest offer is compared with
the average *lowest* offer, since it usually sits well under the average price. Items
that usually have fewer than 3 offers are left out: a third of all items are like that,
and their price is often just one odd listing (a million roubles for a pistol grip).
Flea prices change fast: a cheap offer may be gone by the time you get there.

## Display settings

While the Tarkov window is focused, the app applies a display profile through your
AMD driver (the same Display Color settings as AMD Software: Adrenalin Edition) and
the Windows gamma ramp, and puts your normal settings back when you alt-tab or quit.

| Profile | Brightness | Contrast | Saturation | Gamma | For |
|---------|-----------:|---------:|-----------:|------:|-----|
| balanced | 10 | 110 | 135 | 1.15 | most maps |
| day | 5 | 112 | 140 | 1.05 | bright daytime maps |
| interiors | 15 | 115 | 135 | 1.30 | Labs, Interchange, Reserve bunkers, Factory |
| night | 25 | 105 | 125 | 1.50 | night raids |

Adjust them on the **Display** page; **Preview on the desktop now** shows changes
without the game running.

**Auto-boost in dark areas** (off by default) reads 5 small patches of the game window
4 times a second and eases in extra gamma and brightness when the scene is dark. Use
**Borderless** window mode in Tarkov; in exclusive fullscreen Windows returns black
screenshots.

> **Ban risk: keep auto-boost off.** In February 2023 Battlestate blocked DWM_lut (a screen
> colour filter) for giving "an unfair advantage" and said any similar program would be
> treated as a breach of the Terms of Service and could lead to a ban. A tool that watches
> the screen and brightens dark scenes fits that description. Fixed display profiles are
> less clear-cut; use them at your own risk.

Windows limits how far gamma can move. If high gamma values are refused, double-click
`enable_full_gamma_range.reg` once and reboot. If the screen ever looks wrong:
AMD Software → Display → Display Color → Reset.

On NVIDIA or Intel GPUs the display part falls back to gamma only (brightness and
contrast emulated, no saturation). Everything else works on any PC.

## Hotkeys (while Tarkov is focused)

| Keys | Action |
|------|--------|
| `Ctrl+Alt+1` … `9` | Switch display profile |
| `Ctrl+Alt+0` | Turn display changes off / on |
| `Ctrl+Alt+A` | Turn auto-boost off / on |
| `Ctrl+Alt+P` | Price-check the item under the mouse |
| `Ctrl+Alt+H` | Turn hover price check on / off |
| `Ctrl+Alt+L` | Save a screenshot of your loadout (gear screen) |
| `Ctrl+Alt+K` | Open your tarkov.dev page, so RaidReady can log the kit you're bringing (while queued or in a raid) |

If another program already uses one of these, Windows gives it to that program; the
**Display** page lists any that are taken.

## Where the data comes from

- **[tarkov.dev](https://tarkov.dev)**: a free, open-source community project built from
  the game's own data, live flea market scans, and the official
  [server status page](https://status.escapefromtarkov.com/). The app reads the same
  data files tarkov.dev's website loads (`json.tarkov.dev`). Prices refresh every 15
  minutes, and right after each raid with the game log reader on; quests, hideout and
  the rest every few hours. Item price histories (the 7-day chart and the price watch)
  come from the same files. Everything is cached, so the app still works offline with
  the last data it downloaded.
- **tarkov.dev's website data on GitHub**: which map images exist (and who made them),
  how their interactive maps place game positions (for quest markers), and wipe dates.
- **Map images** are made by the community artists credited on each map. The **Quests**
  map pictures are tarkov.dev's
  [SVG maps](https://github.com/the-hideout/tarkov-dev-svg-maps) (CC BY-NC-SA 4.0), or
  their map tiles.
- The flea fee formula is from tarkov.dev (MIT licence), which follows the game wiki.

Other price sites (such as tarkov-market) need a paid API key, and scraping websites
breaks whenever they change, so they aren't used.

If a page says "Couldn't load this from tarkov.dev", their server is busy; the app keeps
the last data it had and retries on its own. **Settings → Data from tarkov.dev** shows
when each part was last updated, the error if one failed, and refresh buttons.

## Is it safe?

What RaidReady does, and doesn't do:

- It never reads or changes the game's memory, never injects anything into the game, and
  never changes the game's files.
- **Price check**: takes one screenshot around the mouse when you press `Ctrl+Alt+P` and
  reads the item name with Windows' built-in text recognition, the way tools like
  RatScanner do. **Hover price check** (off by default) takes small screenshots around
  the mouse each time it stops while Tarkov is focused and the pointer is showing, to
  spot and read the item's tooltip. Neither presses keys or clicks for you.
- **Auto-boost** (off by default): looks at 5 small patches of the screen a few times a
  second to tell when the scene is dark.
- **Game log reader** (off by default): reads the text log files Tarkov writes, read-only.
- **Where you are, and quest parts from screenshots** (off by default): reads only the
  *names* of the screenshots you take with Tarkov's own key. When one ticks a quest part, a
  small note shows in the corner of the screen for a few seconds.
- **Loadout screenshot**: one picture of the game window, only when you press `Ctrl+Alt+L`.
- **Keys from a screenshot**: only when you press the button, opens your newest Tarkov
  screenshot (or the picture you give it) and reads the key labels on your PC.
- **Display settings**: go through your AMD driver and the Windows gamma ramp, the same
  settings AMD Software changes.
- The app's window is served from your own PC (127.0.0.1) and only that window can use
  it: every request needs a random key created at start-up.
- It only talks to tarkov.dev, GitHub (for updates and map/wipe data), the image hosts
  used by tarkov.dev, TarkovTracker if you add a token, and your own private GitHub
  repository if you turn on Sync for Claude. No accounts, no ads, no
  tracking.

Nobody but Battlestate Games can promise that a third-party tool won't get you banned, and
their rules can change. Use it at your own risk. The code is on GitHub, so you or anyone else
can check every line.

## Command line

With the zip download, use `python\python.exe` in place of `python`.

```
python -m tarkov_display              # open the app (same as run.bat)
python -m tarkov_display watch        # display control + hotkeys only, in a console
python -m tarkov_display price ledx   # look up prices by name
python -m tarkov_display scan --debug # price-check under the mouse every 3 s (testing)
python -m tarkov_display scene        # live auto-boost readings
python -m tarkov_display displays     # show detected AMD displays
python -m tarkov_display apply night  # apply a profile now and leave it on
python -m tarkov_display restore      # undo 'apply'
```

## Standalone .exe

`build_exe.bat` builds `dist\RaidReady.exe`. The .exe can't update itself; rebuild
it after updating the code.

## Development

```
pip install pytest
python -m pytest
python -m tests.demo        # run the app with made-up data on http://127.0.0.1:47999/
```

The tests use fake tarkov.dev responses, so they run on any OS without internet. The ones
that open the window in a browser (`tests/test_ui.py`) also need Playwright and are skipped
without it. Set
`TARKOV_SCHEMA` to tarkov-api's `schema-static.mjs` to also check every query against
tarkov.dev's schema.

Raising `__version__` in `tarkov_display/__init__.py` on the default branch makes GitHub
build both downloads (the app plus its own Python) and publish them as a release:
`RaidReadySetup.exe` (the installer, from `installer/raidready.iss`) and
`RaidReady-windows.zip` (the portable copy). See `.github/workflows/release.yml`.

Two more workflows test what the normal tests can't. **Live data check** runs the app
against tarkov.dev's real files and crawls every page with a headless browser; it runs
every Monday and whenever the data code changes, and GitHub emails the repo owner if it
fails. **Windows tests** runs the suite on Windows and checks the Windows-only parts for
real, including the price check end to end.
