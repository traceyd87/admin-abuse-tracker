ROBLOX ADMIN ABUSE TRACKER - HOW TO USE
=======================================

What it does
  Collects thousands of Roblox games (Roblox's charts plus the Rolimons game
  list), keeps the ones with at least 100 people playing (change MIN_PLAYERS
  near the top of tracker.py), plus any games you list, and checks them for
  scheduled events (the "Events" box
  on a game's page), then opens a page in your browser showing what's
  LIVE NOW and what's COMING UP in the next 14 days, in Brisbane time,
  with live countdowns. Events with "admin" or "abuse" in them get a red
  ADMIN ABUSE badge. It never asks for your Roblox login.

One-time setup
  1. Install Python (free) from https://www.python.org/downloads/
     On Windows, tick "Add python.exe to PATH" on the first install screen.
  2. Put these three files together in one folder, e.g. on your Desktop:
     tracker.py, games.txt, README.txt

Pick your games
  Open games.txt in Notepad (Windows) or TextEdit (Mac).
  Paste one Roblox game link per line (copy it from the address bar on the
  game's page). Save the file.

Run it
  Windows: double-click tracker.py. A black window shows progress, then
           your browser opens the results. Press Enter to close the window.
  Mac:     open the Terminal app, type   python3   and a space, drag
           tracker.py into the window, then press Return.

  Run it again whenever you want fresh times. The results are saved as
  admin-abuse.html in the same folder, which you can reopen any time
  (the countdowns keep ticking, but new events only appear after a re-run).

If a game says "couldn't read its events"
  Roblox may have changed or locked the events feed for that game. Tell
  Claude what the message says and it can adjust the tracker.

Limits
  - It only sees admin abuses the developer scheduled with Roblox Events.
    Surprise admin abuses announced only on Discord/X won't show up.
  - It only checks the games in your list.
