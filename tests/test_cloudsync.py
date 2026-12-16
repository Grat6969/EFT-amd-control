import json
import threading
import time

import pytest

from tarkov_display import cloudsync
from tarkov_display.cloudsync import GitHub, SyncError, Syncer
from fakegithub import FakeGitHub

TOKEN = "github_pat_" + "A1b2C3d4E5" * 5


def gh(fake, repo="garrett/raidready-sync"):
    return GitHub(repo, TOKEN, opener=fake)


def test_parse_repo_and_token():
    assert cloudsync.parse_repo("garrett/raidready-sync") == "garrett/raidready-sync"
    assert cloudsync.parse_repo(" https://github.com/Grat6969/raidready-sync.git/ ") == "Grat6969/raidready-sync"
    assert cloudsync.parse_repo("github.com/a-b/c.d_e") == "a-b/c.d_e"
    for bad in ("", "just-a-name", "a/b/c", "https://gitlab.com/a/b", "-bad/name", "a/b c"):
        with pytest.raises(SyncError):
            cloudsync.parse_repo(bad)
    assert cloudsync.check_token(" " + TOKEN + "\n") == TOKEN
    assert cloudsync.check_token("ghp_" + "x" * 36).startswith("ghp_")
    for bad in ("", "hunter2", "github_pat_short", "PVP_0123456789abcdef01", TOKEN + " extra"):
        with pytest.raises(SyncError):
            cloudsync.check_token(bad)


def test_blob_sha_matches_git():
    # `printf 'hello' | git hash-object --stdin`
    assert cloudsync.blob_sha(b"hello") == "b6fc4c620b67d95f953a5c1c1230aaab5db5a1b0"


def test_first_push_to_an_empty_repo_then_only_changes():
    fake = FakeGitHub(empty=True)
    r = gh(fake).push({"raidready.md": b"# state 1", "loadouts/index.json": b"[]"}, prune_dir="loadouts/")
    assert set(r["changed"]) == {"raidready.md", "loadouts/index.json"}
    files = fake.files()
    assert files["raidready.md"] == b"# state 1"
    assert files["README.md"] == cloudsync.REPO_README.encode()  # the empty repo got a README to start it
    commits = fake.commit_count()
    # Same contents again: no new commit.
    assert gh(fake).push({"raidready.md": b"# state 1", "loadouts/index.json": b"[]"}, prune_dir="loadouts/") is None
    assert fake.commit_count() == commits
    # One file changed: one commit, only that file sent.
    fake.calls.clear()
    r = gh(fake).push({"raidready.md": b"# state 2", "loadouts/index.json": b"[]"}, prune_dir="loadouts/")
    assert r["changed"] == ["raidready.md"]
    assert sum(1 for c in fake.calls if c == ("POST", "/repos/garrett/raidready-sync/git/blobs")) == 1
    assert fake.files()["raidready.md"] == b"# state 2"


def test_prune_removes_old_screenshots_but_keeps_the_rest():
    fake = FakeGitHub(empty=False)
    g = gh(fake)
    g.push({"loadouts/a.jpg": b"A", "loadouts/b.jpg": b"B", "raidready.md": b"x"}, prune_dir="loadouts/")
    # b.jpg is already there (kept, not re-sent); a.jpg was deleted locally; c.jpg is new.
    r = g.push({"loadouts/c.jpg": b"C", "raidready.md": b"x"}, prune_dir="loadouts/", keep={"loadouts/b.jpg"})
    assert sorted(r["changed"]) == ["loadouts/a.jpg", "loadouts/c.jpg"]
    files = fake.files()
    assert "loadouts/a.jpg" not in files and files["loadouts/b.jpg"] == b"B" and files["loadouts/c.jpg"] == b"C"
    assert files["README.md"] == b"hello"  # files outside loadouts/ are never pruned


def test_refuses_public_repos_and_explains_errors():
    with pytest.raises(SyncError, match="public"):
        gh(FakeGitHub(private=False)).push({"a": b"1"})
    with pytest.raises(SyncError, match="allowed to write"):
        gh(FakeGitHub(push=False)).push({"a": b"1"})
    with pytest.raises(SyncError, match="didn't accept the token"):
        gh(FakeGitHub(token_ok=False)).info()
    with pytest.raises(SyncError, match="can't find"):
        gh(FakeGitHub(), repo="garrett/other").info()


def test_retries_once_when_the_branch_moves():
    fake = FakeGitHub(empty=False)
    fake.move_head_once = True
    r = gh(fake).push({"raidready.md": b"state"})
    assert r and fake.files()["raidready.md"] == b"state"
    assert fake.files()["notes.txt"] == b"edited on github"  # the other change is kept, not overwritten


def test_network_errors_become_sync_errors():
    def down(req, timeout=None):
        raise OSError("no route to host")
    with pytest.raises(SyncError, match="Couldn't reach GitHub"):
        GitHub("a/b", TOKEN, opener=down).info()


def test_syncer_coalesces_requests_and_reports():
    runs, statuses = [], []
    ready = {"on": True}
    done = threading.Event()

    def run(reason):
        runs.append(reason)
        done.set()
        return {"commit": "abc", "changed": ["raidready.md"]}

    s = Syncer(lambda: ready["on"], run, statuses.append)
    s.start()
    try:
        assert s.request("raid ended", 0.3)
        assert s.request("quest finished", 0.2)
        assert done.wait(3)
        time.sleep(0.2)
        assert runs == ["raid ended, quest finished"]  # one sync for both
        assert statuses[-1]["ok"] and statuses[-1]["message"] == "Synced 1 file." and statuses[-1]["commit"] == "abc"
        ready["on"] = False
        assert s.request("x", 0) is False  # not set up: nothing scheduled
    finally:
        s.stop()


def test_syncer_failure_is_reported_not_raised():
    def run(reason):
        raise SyncError("GitHub didn't accept the token.")
    s = Syncer(lambda: True, run)
    st = s.sync_now("test")
    assert st["ok"] is False and "token" in st["message"] and not st["running"]
    s2 = Syncer(lambda: True, lambda reason: None)
    assert s2.sync_now()["message"].startswith("Up to date")


# -- the app end to end ---------------------------------------------------------------------

@pytest.fixture()
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    from tests import demo

    demo.install(monkeypatch)
    from tarkov_display.webapp import WebApp

    app = WebApp(open_on_start=False, port=0)
    app.app.prices.refresh()
    for name in ("tasks", "hideout", "maps", "traders"):
        app.store.refresh(name)
    published = []
    app.publish = lambda event, data: published.append((event, data))
    app.published = published
    yield app
    app.syncer.stop()
    app.link.stop_logs()
    app.server.httpd.server_close()


def test_sync_settings_validate_and_hide_the_token(web):
    with pytest.raises(ValueError, match="your-name/repo-name"):
        web.sync_change({"repo": "nope"})
    with pytest.raises(ValueError, match="GitHub token"):
        web.sync_change({"token": "abc"})
    st = web.sync_change({"repo": "https://github.com/garrett/raidready-sync", "token": TOKEN, "keepShots": 5})
    assert st["repo"] == "garrett/raidready-sync" and st["token"] != TOKEN and st["token"].endswith(TOKEN[-4:])
    assert st["keepShots"] == 10  # at least 10
    stored = json.loads((web.cfg_dir / "config.json").read_text())["sync"]["token"]
    assert stored.startswith(("dpapi:", "plain:"))  # encrypted on Windows (see secretstore)
    assert web.sync_state()["token"] and TOKEN not in json.dumps(web.sync_state())
    assert web.sync_change({"token": ""})["token"] is None
    with pytest.raises(ValueError, match="Set the repository and token"):
        web.sync_now()


def test_sync_sends_export_kit_and_screenshots(web, monkeypatch):
    fake = FakeGitHub(empty=True)
    monkeypatch.setattr(cloudsync.urllib.request, "urlopen", fake)
    web.sync_change({"repo": "garrett/raidready-sync", "token": TOKEN, "keepShots": 10})
    shot = web.shots.add(b"\xff\xd8 fake jpeg", "jpg", "regular", 2560, 1440)
    st = web.sync_now()
    assert st["last"]["ok"] and st["last"]["commit"]
    files = fake.files()
    assert files["raidready.md"].decode().startswith("# RaidReady export for Claude")
    assert files["loadouts/" + shot["file"]] == b"\xff\xd8 fake jpeg"
    index = json.loads(files["loadouts/index.json"])
    assert index[0]["file"] == shot["file"] and "synced" not in index[0]
    assert json.loads(files["kit-history.json"])["current"] == "regular"
    assert web.shots.snapshot()[0]["synced"] is True
    # Nothing new: no new commit, and the picture isn't read or sent again.
    commits = fake.commit_count()
    web.sync_now()
    assert fake.commit_count() == commits
    # Old pictures pruned locally disappear from GitHub too.
    for i in range(12):
        web.shots.add(b"pic%d" % i, "jpg", "regular", now=time.time() + i + 1)
    web.sync_now()
    names = {p for p in fake.files() if p.startswith("loadouts/") and p.endswith(".jpg")}
    assert len(names) == 10 and "loadouts/" + shot["file"] not in names
    assert web.app.config.sync.last["ok"] is True


def test_profile_fetch_records_kit_and_export_has_it(web, monkeypatch):
    from tests.test_kits import NAMES, profile_with_kit

    monkeypatch.setattr(web, "_account_id", lambda: "1234567")
    monkeypatch.setattr(web, "_item_names", lambda: dict(NAMES))
    raw = profile_with_kit()
    from tarkov_display import playerprofile

    def fetch(aid, mode, names=None, force=False):
        return {"accountId": aid, "mode": mode, "fetched": time.time(), "profile": playerprofile.summarize(raw, None, names)}

    monkeypatch.setattr(web.profiles, "fetch", fetch)
    history = web.kits_for("regular")
    web.profile_refresh(force=True)  # a copy taken in the stash: not counted
    assert history.snapshot() == []
    history.queued(now=1_799_999_900)
    history.loaded(scav=False, now=1_799_999_950)
    web.profile_refresh(force=True)  # tarkov.dev's copy (updated 1_800_000_000) is from this raid
    assert len(history.snapshot()) == 1
    web.profile_refresh(force=True)  # same profile again: not counted twice
    assert len(history.snapshot()) == 1
    history.ended(now=1_800_000_050)
    text = web.advisor_text()
    assert "## My usual kit" in text and "not counted yet" in text  # worn once so far
    history.queued(now=1_800_000_080)
    history.loaded(scav=False, now=1_800_000_090)
    raw = profile_with_kit(raids=101, updated=1_800_000_100)  # the same kit the next raid
    web.profile_refresh(force=True)
    text = web.advisor_text()
    assert "## My usual kit" in text and "M4A1" in text
    assert web.kits_state()["average"]["weapons"][0]["name"] == "M4A1"


def test_loadout_hotkey_saves_and_reports(web, monkeypatch):
    from tarkov_display import loadoutshot

    w, h = 64, 48
    monkeypatch.setattr(loadoutshot, "capture_game", lambda names: (bytes([40, 80, 120, 0]) * (w * h), w, h))
    entry = web.loadout_shot()
    assert entry and (web.shots.folder / entry["file"]).is_file()
    assert any(e == "gamelog" and d["kind"] == "loadout" for e, d in web.published)
    raw = web.shot_file(entry["file"])
    assert raw.body[:2] in (b"\xff\xd8", b"\x89P")

    def fail(names):
        raise loadoutshot.LoadoutError("Tarkov isn't running.")
    monkeypatch.setattr(loadoutshot, "capture_game", fail)
    assert web.loadout_shot() is None
    assert web.published[-1][1]["kind"] == "loadout_error"
    with pytest.raises(KeyError):
        web.shot_file("../config.json")


def test_game_log_events_trigger_syncs_and_tie_screenshots_to_raids(web, monkeypatch):
    from tarkov_display import gamelogs
    from tests import demo

    requests = []
    monkeypatch.setattr(web.syncer, "request", lambda reason, delay=30: requests.append((reason, delay)) or True)
    monkeypatch.setattr(web, "_in_background", lambda fn: None)  # no real price refresh
    shot = web.shots.add(b"kit", "jpg", "regular")

    def ev(kind, data, history=False):
        web.link._on_event(gamelogs.Event(kind, time.strftime("%Y-%m-%d %H:%M:%S"), data, "regular"), history)

    ev("raid", {"map": "bigmap", "raidId": "AB12CD", "online": True})
    tied = web.shots.snapshot()[0]
    assert (tied["map"], tied["raidId"]) == ("Customs", "AB12CD")
    painkiller = next(q for q in demo.QUESTS if q["name"] == "Painkiller")
    ev("quest", {"questId": painkiller["id"], "status": "finished"})
    ev("quest", {"questId": painkiller["id"], "status": "finished"})  # already done: no second sync
    ev("raid_end", {"map": "bigmap", "raidId": "AB12CD"})
    ev("raid_end", {"map": None, "raidId": None})  # the same raid's end from the other log
    assert requests == [("quest finished", 20), ("raid ended", 120)]
    # Old events read from earlier logs never sync.
    ev("quest", {"questId": next(q for q in demo.QUESTS if q["name"] == "Debut")["id"], "status": "finished"}, history=True)
    ev("raid_end", {"map": "bigmap", "raidId": "ZZ"}, history=True)
    assert len(requests) == 2
    assert shot["file"] == tied["file"]


def test_sync_turns_on_and_runs_in_the_background(web, monkeypatch):
    fake = FakeGitHub(empty=True)
    monkeypatch.setattr(cloudsync.urllib.request, "urlopen", fake)
    web.syncer.start()
    web.sync_change({"repo": "garrett/raidready-sync", "token": TOKEN})
    assert not web.syncer.request("x", 0)  # set up but not turned on: nothing automatic
    web.sync_change({"enabled": True})  # turning it on syncs a few seconds later
    deadline = time.time() + 10
    while time.time() < deadline and "raidready.md" not in fake.files():
        time.sleep(0.1)
    assert "raidready.md" in fake.files()
    assert any(e == "sync" for e, d in web.published)
    assert web.sync_state()["last"]["reason"] == "sync turned on"


def test_sync_test_reports_problems(web, monkeypatch):
    monkeypatch.setattr(cloudsync.urllib.request, "urlopen", FakeGitHub(private=False))
    web.sync_change({"repo": "garrett/raidready-sync", "token": TOKEN})
    with pytest.raises(ValueError, match="public"):
        web.sync_test()
    monkeypatch.setattr(cloudsync.urllib.request, "urlopen", FakeGitHub(push=False))
    with pytest.raises(ValueError, match="can read this repository but not write"):
        web.sync_test()
    monkeypatch.setattr(cloudsync.urllib.request, "urlopen", FakeGitHub())
    assert web.sync_test()["ok"]
