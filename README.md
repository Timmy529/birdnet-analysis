# Roost

A dashboard for your [BirdNET-Pi](https://github.com/Nachtzuster/BirdNET-Pi) nodes that runs on your laptop instead of on the Pi. It copies the detections over your home network, does the heavy work here, and can write corrections back.

![The dashboard, with made-up birds](docs/dashboard.png)

## Start

**Windows:** download [Roost-Setup.exe](https://github.com/Timmy529/birdnet-analysis/releases/latest/download/Roost-Setup.exe) and open it. Nothing else is needed. If Windows says it protected your PC, click **More info**, then **Run anyway**: the installer isn't signed.

**Mac, Linux, or Windows without the installer:** you need [Python 3.9 or newer](https://www.python.org/downloads/) (on Windows, tick **Add python.exe to PATH** in the installer). Then download this repository (green **Code** button, **Download ZIP**, unpack it) or clone it, and:

| | |
|---|---|
| Windows | double-click `start.bat` |
| Mac | double-click `start.command` (the first time: right-click, Open) |
| Linux | `./start.sh` |

The page opens at <http://localhost:8790>. The first start needs the internet for a minute, to install SSH support. After that Roost works without it.

To look around with made-up birds first: `start.bat --demo` or `./start.sh --demo`. Your own data isn't touched.

## Connect a node

Under **Nodes**, add the address you open BirdNET-Pi with, for example `birdframe.local`, and press **Save and test**. Then sync **All time** once, so that trends and forecasts have something to go on.

Two ways to connect, and SSH is worth the extra minute:

| | Web only | With SSH |
|---|---|---|
| You fill in | the address (and BirdNET-Pi's password, if you set one) | also the Pi's user name and password, or a key file |
| A sync transfers | the whole database, if it changed | only the period you choose |
| Change a detection to another bird | yes, but BirdNET-Pi sets its confidence to 0 on the node, and birds with an apostrophe (Cooper's Hawk) can't be written | yes, confidence kept |
| Declassify | yes, for good on the node | yes, can be undone |
| Archive: move old days here and free up the Pi | a copy only | yes |

If the name doesn't resolve on your network, use the IP address.

## What's in it

- **Dashboard**: *Edit dashboard* adds, moves and resizes widgets and sets their period. Make as many dashboards as you like.
- **Species**: everything about one bird: pictures, hours, seasons, best recordings, which birds it keeps company with.
- **Review & fix**: see below.
- **Trends** and **Explore**: arrivals and departures, dawn chorus, diversity, year against year; or choose birds, a measure, a time axis and a split yourself.
- **Forecast**: the chance of hearing each bird over the next two weeks, expected arrivals, and how well the forecast did on days that already happened.
- **Rare birds**: two scores. *Rarity* is how unusual the bird is here; *evidence* is how well the detections back it up. A rare bird with weak evidence is more often a mix-up than a find.
- **Around you**: which birds are heading your way on migration, which others near you hear and you don't, and unusual sightings. See below.
- **History**: *Twin days* finds the days in your own data that were most like a given day. *The area through the years* gets a species' reports around you from [GBIF](https://www.gbif.org), as a share of all bird reports.
- **Several nodes**: every detection has its node's tag. The buttons at the top switch between the unified picture and single nodes. Calls of the same species on different nodes within 15 seconds count once; change that in Settings.

## Your dashboard

Press **Edit dashboard**. Drag a card by its title to move it, and by its corner to resize it (double-click the corner for the usual height). The arrow keys do the same. **Add a card** has some to track your own things: one number, your own chart, birds to watch, a note. The sliders button on every card chooses how it is shown (columns, line, 24-hour clock, pictures, table...), its period, its node and its title. You can have several dashboards.

What you don't want to see can go: every card on the other pages has a button to hide it, and **Settings, What you want to see** switches off whole pages, the filters at the top, pictures and reminders, and brings things back.

## Around you

Off until you press **Look around me**. It then asks twice a day while Roost is open:

- [BirdWeather](https://www.birdweather.com), which collects what public sound stations hear. Roost compares detections per station in five belts, from far north to far south of you, over five weeks and with the same weeks last year. A bird is *heading your way* when there are more of them on the side it comes from, and either its centre is shifting the way the season goes, or it is building up there while last year's calendar says its time here is still ahead. No account needed.
- [eBird](https://ebird.org), the Cornell Lab's sightings by birders, if you add your own free key: unusual birds, and what else was seen within 50 km. The key is for personal, non-commercial use, and is kept on your computer.

A bird others near you reported lately also gets 15 points more evidence in the rarity score.

Tried on 12 past dates and places in the eastern half of the US during migration, 182 of the 204 birds it called *heading your way* (89%) became at least 1.5 times as frequent in that region in the four weeks after, against about a third of the other birds. Some of its limits were set with these same dates, so expect a little less. In November it was right 7 times out of 11, and in December no better than chance, so between the seasons (December to mid January, and mid June to early July) it says nothing. And it means that they reach your region, not that one will sit by your microphone.

## Fixing misclassifications

Listen, then confirm, change or declassify: one detection, a selection, everything that matches a filter, or by a rule ("this species below 80% at this node is the gate"). It shows in Roost at once, and over SSH it is written to the node a few seconds after your last change. If the node is off, that happens when it is back. Undo is written too. Without an SSH login BirdNET-Pi can't take a correction back, so there it waits until you press **Write changes**. Settings can change either.

Over SSH, the node's database is backed up first to `~/roost-backups` (the last three are kept, at most one an hour), and declassified clips move to `~/BirdSongs/Roost_Removed` on the Pi for 90 days instead of being deleted.

## Archive

The node is the one source for everything that isn't archived. **Archive and clear the node** moves older days here in one go:

1. It copies the period's records (a database file in BirdNET-Pi's own format) and sound clips to this computer.
2. It checks the copy: every record against the node's database, and every clip by its SHA-256 checksum, worked out on both sides. A clip that differs is fetched once more. If anything still differs, nothing is cleared.
3. Only then it clears the period from the node: the clips, their spectrograms, and the records, after a backup of the database there.

Today always stays on the node, and so do clips you protected in BirdNET-Pi and detections with corrections that aren't written yet. In Roost nothing changes: archived days stay in all charts, and their clips still play.

Afterwards this computer has the only copy, so back up the archive folder. BirdNET-Pi's own statistics lose those days, and it may announce old birds as new; there is a tick box to clear only the clips, which are nearly all of the space. **Only save a copy** clears nothing.

## Updates

**Settings, Update** gets the latest version from this repository's default branch, tests it, and restarts. If it won't run, the version before is put back. Your data stays as it is.

## Your data

Everything is in the `data` folder next to the program (with the installer: `%LocalAppData%\Programs\Roost\data`; uninstalling leaves it there): back it up to back up Roost. Node passwords are stored there as plain text, so keep the folder to yourself.

Only this computer can open the page. `--lan` lets others on your network in; there is no password, so only do that at home.

Roost goes online for five things only: installing SSH support, updates, bird pictures (it sends species names to Wikipedia) and area history when you ask for it (it sends species names and a rough box around your nodes to GBIF), and *Around you* once you switch it on (it sends a rough place, rounded to a tenth of a degree, to BirdWeather and eBird).

Options: `--port 9000`, `--data D:\birds`, `--lan`, `--demo`, `--no-browser`.

## Tests

```
python -m unittest
```

## Making a release

Raise `VERSION` in `roost/__init__.py`, add a heading for it to `CHANGELOG.md`, then make a release on GitHub with a new tag of the same number, such as `v1.1.0`. A few minutes later GitHub has tested it on Windows and added the installer.

## Credits

Species texts are from [Wikipedia](https://en.wikipedia.org) (CC BY-SA 4.0). Pictures come from Wikimedia Commons, each with its credit on the bird's page. State counts are from [iNaturalist](https://www.inaturalist.org), area history from [GBIF](https://www.gbif.org), live detections from [BirdWeather](https://www.birdweather.com), sightings from [eBird](https://ebird.org). Detections are by [BirdNET](https://birdnet.cornell.edu), made by the Cornell Lab of Ornithology and Chemnitz University of Technology.
