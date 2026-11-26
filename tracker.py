"""
Roblox Admin Abuse Tracker
--------------------------
Checks the Roblox games listed in games.txt for scheduled events
(the "Events" box on a game's page), then opens a page in your web
browser showing what's LIVE NOW and what's COMING UP, in Brisbane time.

How to use: see README.txt in this folder.
No login, password or API key is needed or used.
"""

import json
import os
import re
import sys
import time
import urllib.request
import urllib.error
import webbrowser
import html
from pathlib import Path
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- settings
# Brisbane is UTC+10 all year (Queensland has no daylight saving).
LOCAL_TZ = timezone(timedelta(hours=10), "Brisbane")
LOCAL_TZ_NAME = "Brisbane time"

# Words that mark an event as an admin abuse. Other events are still shown,
# just lower down.
ADMIN_WORDS = ["admin", "abuse"]

# How far ahead to show upcoming events.
DAYS_AHEAD = 14

# >>> MINIMUM PLAYERS: only games with at least this many people playing right
# now are checked. Change this number to check more or fewer games.
MIN_PLAYERS = 100

# Where to find games. Games in games.txt are always checked, whatever their
# player count.
USE_CHARTS = True       # Roblox's own charts (Top Playing, Trending, ...)
USE_ROLIMONS = True     # Rolimons' big public list of several thousand games
MAX_GAMES = 3000        # safety cap so a run finishes in time
TIME_BUDGET_MIN = 12    # stop checking after this many minutes and publish
                        # what was found (busiest games are checked first)
CHART_SORTS = ["top-playing-now", "top-trending", "up-and-coming", "most-popular",
               "top-rated", "top-earning", "top-paid-access", "fun-with-friends"]
GENRES = ["adventure", "action", "simulation", "obby", "roleplay", "rpg", "shooter",
          "survival", "strategy", "sports", "party", "puzzle", "horror", "racing",
          "entertainment", "social", "shopping", "education", "utility"]

# How many games to check at the same time (higher = faster, but Roblox may
# start refusing if it's too high).
WORKERS = 6

# If True, only events that look like admin abuse are shown.
ADMIN_ONLY = True

HERE = os.path.dirname(os.path.abspath(__file__))
GAMES_FILE = os.path.join(HERE, "games.txt")
OUTPUT_FILE = os.path.join(HERE, "admin-abuse.html")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (personal admin-abuse tracker)",
    "Accept": "application/json",
}


# ---------------------------------------------------------------- helpers
def get_json(url, tries=3):
    for attempt in range(tries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries - 1:  # too many requests: wait, retry
                time.sleep(5 * (attempt + 1))
                continue
            raise


def read_games():
    """Return a list of place IDs from games.txt (links or plain numbers)."""
    if not os.path.exists(GAMES_FILE):
        print("Couldn't find games.txt next to this program.")
        return []
    ids = []
    with open(GAMES_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            m = re.search(r"/games/(\d+)", line) or re.fullmatch(r"(\d+)", line)
            if m:
                ids.append(m.group(1))
            else:
                print(f"  Skipping a line I don't understand: {line}")
    return ids


def chart_games():
    """Collect games from Roblox's public charts (Top Playing, Trending, etc.).
    Each chart holds about 100 games; duplicates are removed.
    Returns {universeId: placeId}. Player counts go into PLAYERS."""
    import uuid
    session = str(uuid.uuid4())
    base = "https://apis.roblox.com/explore-api/v1"
    sort_ids = list(CHART_SORTS) + [f"trending-in-{g}" for g in GENRES]
    found = {}
    try:
        data = get_json(f"{base}/get-sorts?sessionId={session}&device=computer&country=all")
        for s in data.get("sorts", []):
            sid = s.get("sortId")
            if sid and sid not in sort_ids and s.get("contentType", "Games") == "Games":
                sort_ids.append(sid)
            for g in s.get("games", []) or []:
                add_chart_game(found, g)
    except Exception as e:
        print(f"  Couldn't read the chart list ({e}).")
    for sid in sort_ids:
        try:
            data = get_json(f"{base}/get-sort-content?sessionId={session}&sortId={sid}"
                            f"&device=computer&country=all")
            for g in data.get("games", []) or []:
                add_chart_game(found, g)
        except Exception:
            pass
        time.sleep(1.3)  # Roblox allows ~50 chart requests a minute
    return found


PLAYERS = {}  # universeId -> players right now (when known)


def add_chart_game(found, g):
    uid = g.get("universeId")
    if uid:
        found.setdefault(uid, g.get("rootPlaceId"))
        if isinstance(g.get("playerCount"), int):
            PLAYERS[uid] = g["playerCount"]


def rolimons_places():
    """Rolimons keeps a public list of thousands of Roblox games with live
    player counts. Returns {placeId: players}."""
    out = {}
    try:
        data = get_json("https://api.rolimons.com/games/v1/gamelist")
        for pid, v in (data.get("games") or {}).items():
            vals = v if isinstance(v, list) else [v]
            players = next((x for x in vals if isinstance(x, int)), None)
            out[str(pid)] = players
    except Exception as e:
        print(f"  Couldn't read the Rolimons list ({e}).")
    return out


START = time.time()


def out_of_time():
    return time.time() - START > TIME_BUDGET_MIN * 60


def run_parallel(fn, items):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(fn, items))


def place_to_universe(place_id):
    data = get_json(f"https://apis.roblox.com/universes/v1/places/{place_id}/universe")
    return data.get("universeId")


def game_names(universe_ids):
    names = {}
    if not universe_ids:
        return names
    ids = ",".join(str(u) for u in universe_ids)
    try:
        data = get_json(f"https://games.roblox.com/v1/games?universeIds={ids}")
        for g in data.get("data", []):
            names[g["id"]] = {"name": g.get("name"), "playing": g.get("playing"),
                              "placeId": g.get("rootPlaceId")}
    except Exception as e:
        print(f"  Couldn't look up game names ({e}).")
    return names


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def normalise_event(raw):
    """Roblox has used a few different shapes for events; handle them all."""
    t = raw.get("eventTime") or {}
    start = parse_time(t.get("startUtc") or raw.get("startTime") or raw.get("startUtc"))
    end = parse_time(t.get("endUtc") or raw.get("endTime") or raw.get("endUtc"))
    return {
        "id": str(raw.get("id", "")),
        "title": raw.get("displayTitle") or raw.get("title") or "(untitled event)",
        "subtitle": raw.get("displaySubtitle") or raw.get("subtitle") or "",
        "description": raw.get("displayDescription") or raw.get("description") or "",
        "status": (raw.get("eventStatus") or "").lower(),
        "start": start,
        "end": end,
    }


def fetch_events(universe_id):
    """Ask Roblox for a game's events. Returns (events, error_message)."""
    urls = [
        f"https://apis.roblox.com/virtual-events/v1/universes/{universe_id}/virtual-events",
        f"https://apis.roblox.com/virtual-events/v2/universes/{universe_id}/experience-events",
    ]
    last_error = None
    for url in urls:
        try:
            data = get_json(url)
        except urllib.error.HTTPError as e:
            last_error = f"Roblox said {e.code}"
            continue
        except Exception as e:
            last_error = str(e)
            continue
        items = data.get("data") or data.get("gameEvents") or data.get("virtualEvents") or []
        return [normalise_event(x) for x in items], None
    return [], last_error


def is_admin_abuse(ev):
    text = f"{ev['title']} {ev['subtitle']} {ev['description']}".lower()
    return any(w in text for w in ADMIN_WORDS)


def fmt_local(dt):
    if not dt:
        return "?"
    local = dt.astimezone(LOCAL_TZ)
    return local.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


# ---------------------------------------------------------------- page
def build_page(rows, problems, checked_at, game_count=0):
    now = datetime.now(timezone.utc)
    live = [r for r in rows if r["start"] and r["start"] <= now and (not r["end"] or r["end"] > now)]
    soon = [r for r in rows if r["start"] and r["start"] > now
            and r["start"] <= now + timedelta(days=DAYS_AHEAD)]
    live.sort(key=lambda r: (not r["admin"], r["end"] or now))
    soon.sort(key=lambda r: r["start"])

    def card(r, is_live):
        when = (f"Ends {fmt_local(r['end'])}" if is_live
                else f"{fmt_local(r['start'])} &ndash; {fmt_local(r['end'])}")
        target = r["end"] if is_live else r["start"]
        badge = '<span class="badge">ADMIN ABUSE</span>' if r["admin"] else ""
        game_link = f"https://www.roblox.com/games/{r['placeId']}" if r["placeId"] else "#"
        event_link = f"https://www.roblox.com/events/{r['id']}" if r["id"] else game_link
        desc = html.escape(r["description"][:220]) + ("&hellip;" if len(r["description"]) > 220 else "")
        return f"""
      <div class="card{' admin' if r['admin'] else ''}">
        <div class="game"><a href="{game_link}" target="_blank">{html.escape(r['game'])}</a>{f" &middot; {r['players']:,} playing" if r.get('players') else ""} {badge}</div>
        <div class="title"><a href="{event_link}" target="_blank">{html.escape(r['title'])}</a></div>
        <div class="when">{when}</div>
        <div class="count" data-t="{int(target.timestamp()) if target else 0}" data-live="{1 if is_live else 0}"></div>
        <div class="desc">{desc}</div>
      </div>"""

    live_html = "".join(card(r, True) for r in live) or '<p class="empty">Nothing live right now.</p>'
    soon_html = "".join(card(r, False) for r in soon) or '<p class="empty">No upcoming events found.</p>'
    prob_html = ""
    if problems:
        items = "".join(f"<li>{html.escape(p)}</li>" for p in problems)
        prob_html = f'<div class="problems"><b>Couldn\'t check some games:</b><ul>{items}</ul></div>'

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Admin Abuse Tracker</title>
<style>
  :root {{ --bg:#f6f7fb; --card:#fff; --text:#1b1d24; --muted:#666b78; --accent:#e5484d; --line:#e3e5ec; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg:#111318; --card:#1b1e25; --text:#eceef3; --muted:#9aa0ad; --accent:#ff6369; --line:#2a2e37; }}
  }}
  body {{ background:var(--bg); color:var(--text); font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
         margin:0; padding:24px 16px; }}
  main {{ max-width:880px; margin:0 auto; }}
  h1 {{ margin:0 0 4px; font-size:26px; }}
  h2 {{ margin:28px 0 10px; font-size:18px; }}
  .meta {{ color:var(--muted); font-size:14px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:12px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; }}
  .card.admin {{ border-color:var(--accent); }}
  .game {{ font-size:13px; color:var(--muted); }}
  .title {{ font-weight:600; margin:4px 0; }}
  .when {{ font-size:14px; }}
  .count {{ font-size:14px; font-weight:600; color:var(--accent); margin-top:4px; }}
  .desc {{ font-size:13px; color:var(--muted); margin-top:6px; }}
  .badge {{ background:var(--accent); color:#fff; font-size:11px; font-weight:700; padding:2px 6px; border-radius:6px; }}
  a {{ color:inherit; }}
  .empty {{ color:var(--muted); }}
  .problems {{ margin-top:28px; font-size:14px; color:var(--muted); }}
</style></head>
<body><main>
  <h1>Admin Abuse Tracker</h1>
  <div class="meta">All times in {LOCAL_TZ_NAME}. Checked {game_count} games with {MIN_PLAYERS}+ players at {fmt_local(checked_at)}.</div>
  <h2>🔴 Live now ({len(live)})</h2>
  <div class="grid">{live_html}</div>
  <h2>⏰ Coming up, next {DAYS_AHEAD} days ({len(soon)})</h2>
  <div class="grid">{soon_html}</div>
  {prob_html}
</main>
<script>
function tick() {{
  const now = Date.now() / 1000;
  document.querySelectorAll('.count').forEach(el => {{
    const t = +el.dataset.t; if (!t) return;
    let s = Math.max(0, Math.round(t - now));
    const d = Math.floor(s / 86400); s %= 86400;
    const h = Math.floor(s / 3600); s %= 3600;
    const m = Math.floor(s / 60); s %= 60;
    const txt = (d ? d + 'd ' : '') + (d || h ? h + 'h ' : '') + m + 'm ' + s + 's';
    el.textContent = el.dataset.live === '1' ? 'Ends in ' + txt : 'Starts in ' + txt;
  }});
}}
tick(); setInterval(tick, 1000);
</script>
</body></html>"""


# ---------------------------------------------------------------- main
def main():
    print("Roblox Admin Abuse Tracker\n")
    problems = []
    universes = {}          # universeId -> placeId
    must_check = set()      # games from games.txt: always checked

    if USE_CHARTS:
        print("Reading Roblox's game charts (takes about a minute)...")
        universes.update(chart_games())
        print(f"  {len(universes)} games on the charts.")

    # Place IDs that still need turning into universe IDs: games.txt + Rolimons.
    my_places = read_games()
    places = {pid: None for pid in my_places}
    if USE_ROLIMONS:
        print("Reading the Rolimons game list...")
        rl = rolimons_places()
        busy = {p: n for p, n in rl.items() if n is None or n >= MIN_PLAYERS}
        print(f"  {len(rl)} games listed, {len(busy)} with {MIN_PLAYERS}+ players.")
        for p, n in busy.items():
            places.setdefault(p, n)
    known_places = {str(v) for v in universes.values()}
    todo = [p for p in places if p not in known_places]
    todo = sorted((p for p in todo if p not in my_places),
                  key=lambda p: -(places.get(p) or 0))
    todo = my_places + todo
    todo = todo[:MAX_GAMES]
    if todo:
        print(f"Looking up {len(todo)} games...")

        def lookup(pid):
            if time.time() - START > TIME_BUDGET_MIN * 60 * 0.4 and pid not in my_places:
                return pid, None, "skipped"
            try:
                return pid, place_to_universe(pid), None
            except Exception as e:
                return pid, None, str(e)
        for pid, uid, err in run_parallel(lookup, todo):
            if uid:
                universes.setdefault(uid, pid)
                if pid in my_places:
                    must_check.add(uid)
            elif pid in my_places:
                problems.append(f"Game {pid}: couldn't look it up ({err or 'not found'}).")

    if not universes:
        print("No games found. Add some Roblox game links to games.txt and try again.")
        return

    # Names and live player counts, 50 games per request.
    info = {}
    ids = list(universes)
    for batch in run_parallel(game_names, [ids[i:i + 50] for i in range(0, len(ids), 50)]):
        info.update(batch)

    def players(uid):
        n = (info.get(uid) or {}).get("playing")
        return n if isinstance(n, int) else PLAYERS.get(uid)

    check = [u for u in universes
             if u in must_check or players(u) is None or players(u) >= MIN_PLAYERS]
    check.sort(key=lambda u: (u not in must_check, -(players(u) or 0)))
    check = check[:MAX_GAMES]
    print(f"Checking {len(check)} games with {MIN_PLAYERS}+ players for events "
          f"(a few minutes)...")

    done = [0]

    skipped = [0]

    def check_one(u):
        if out_of_time() and u not in must_check:
            skipped[0] += 1
            return (u, [], None)
        r = (u, *fetch_events(u))
        done[0] += 1
        if done[0] % 100 == 0:
            print(f"  {done[0]} of {len(check)} checked...")
        return r

    # Quick test first: if Roblox refuses the first games, stop early instead
    # of spending the whole run on refusals.
    probe = run_parallel(check_one, check[:12])
    if probe and all(err for _, _, err in probe):
        print(f"Roblox refused event checks for the first {len(probe)} games: "
              f"{probe[0][2]}. Stopping early.")
        problems.append(f"Roblox refused to share events ({probe[0][2]}), so no games "
                        f"could be checked this time.")
        results = probe
    else:
        results = probe + run_parallel(check_one, check[12:])
    rows = []
    failed = 0
    for uid, events, err in results:
        pid = universes[uid]
        name = (info.get(uid) or {}).get("name") or f"Game {pid}"
        if err:
            failed += 1
            if failed <= 10:
                problems.append(f"{name}: couldn't read its events ({err}).")
        for ev in events:
            ev.update(game=name, placeId=(info.get(uid) or {}).get("placeId") or pid,
                      admin=is_admin_abuse(ev), players=players(uid))
            if ev["admin"] or not ADMIN_ONLY:
                rows.append(ev)
    if failed > 10:
        problems.append(f"...and {failed - 10} more games couldn't be read.")
    if skipped[0]:
        problems.append(f"Ran out of time before checking {skipped[0]} of the quieter games.")
        print(f"  Ran out of time; skipped {skipped[0]} quieter games.")
    universes = [u for u in check][:len(check) - skipped[0]]

    page = build_page(rows, problems, datetime.now(timezone.utc), len(universes))
    out = os.environ.get("TRACKER_OUTPUT", OUTPUT_FILE)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"\nFound {len(rows)} events. Saved to {out}")
    for p in problems:
        print("  Note:", p)
    if not os.environ.get("CI"):
        try:
            webbrowser.open(Path(out).as_uri())
        except Exception:
            print("Open that file in your browser to see the results.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("\nSomething went wrong:", e)
    if sys.platform.startswith("win") and not os.environ.get("CI"):
        input("\nPress Enter to close this window.")
