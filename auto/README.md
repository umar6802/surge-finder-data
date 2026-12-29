# Automatic updates

These scripts keep parts of `data.json` fresh from official feeds, using GitHub Actions. Each run starts
the next one about 15 minutes later.
Nothing here needs anyone's computer to be on.

## The rules they follow

1. **They only change rows they added themselves.** `auto/state.json` remembers which rows those are.
   Every other row, including everything the daily check adds, is left exactly as it is.
   The one exception is a live alert from the cloud check that has gone 8 hours without being confirmed (see below).
2. **Every new row is checked** with the same limits the daily script uses, and the whole file is checked
   again before saving. If anything looks wrong, nothing is saved.
3. **If a feed fails or looks odd, its last good rows stay** until they run out by date. Live train and tram
   alerts carry an end time one to two hours ahead, so they disappear by themselves if the updater ever
   stops. Live motorway closures last for today only and are cleared an hour after their feed fails.
4. **Two updates can never clash.** Only one run happens at a time, and a run that finds someone else has
   saved first starts again from their version. Nothing is ever force-pushed.
5. **Accuracy first.** When a feed is unclear, or disagrees with another source, the row is left out.

## What runs when

| How often | What it checks |
|---|---|
| Every 15 minutes | Metrolink tram closures. With keys: train disruption, cancelled trains, live motorway closures |
| Six times a day | Planned motorway closures for the next 7 days. With a key: arena and concert listings |
| Once a day | Bank holidays, football kick-off changes, and shows at Manchester Central, Depot Mayfield (Warehouse Project), Albert Hall, Bridgewater Hall, Stockport Plaza, Parr Hall, King George's Hall, and Sale Sharks home games |

`data.json` is only saved, and its `STAMP` only changes, when something really changed.

### How it keeps time

GitHub's own timers often never start on a new repository, so the job does not rely on them. When a run
of **Update data** finishes, it waits about 15 minutes and then starts the next run itself. GitHub does the
waiting (a 14-minute wait timer on the `tick` environment, under Settings > Environments), so no machine
sits idle. If that timer is ever removed, the job waits by itself instead, so runs can never come faster.
The timer box is in minutes: it must say 14. Do not add required reviewers to `tick`. If a run of
**Update data** shows as waiting for much more than 15 minutes, that setting is wrong: put it right and
cancel the waiting run.

If the chain of runs ever stops, any of these starts it again: the next save by the daily check,
GitHub's hourly timer (when it works), or pressing **Actions > Update data > Run workflow**.
To stop it on purpose, disable the workflow (**Actions > Update data > ... > Disable workflow**) and then
cancel the run that shows as waiting. Cancelling alone only pauses it until the daily check next saves.

A run started by hand with **Look only** ticked, or with only the live or slow checks chosen, is a one-off:
it does its job and does not start another run.

## Live alerts from the cloud check

A separate cloud task (not in this repo) looks every three hours for train trouble and motorway closures
that are going on right now, and keeps a few "live alert" rows in the train and road lists. Each one ends
with the day and time it was last confirmed, for example `(checked Tue 15:10)`. It saves them with
`auto/live_alerts.py`, which starts its list again at every run: an alert it could not confirm again is gone.

- The scripts here never reword a live alert. A road feed does not step aside for one, and does not read
  its going as a row taken out by hand, so a crash and planned works on the same stretch can both show.
- A live train alert still stands in for a feed's row about the same trouble, so nothing is counted twice.
- A live alert that has not been confirmed again for 8 hours is cleared, in case the cloud task has stopped.
- Never end a row of your own with `(checked Day HH:MM)`. That ending marks a row the cloud check owns,
  and it will be removed.

## Keys

Some feeds need a free key. Keys go in **Settings > Secrets and variables > Actions** and nowhere else:
never in a file, an issue or a commit, because this repo is public. A feed whose key is missing is skipped.

| Secret name | Feed |
|---|---|
| `RAIL_INCIDENTS_KEY` | Rail Data Marketplace: Knowledgebase Incidents |
| `RAIL_BOARDS_KEY` | Rail Data Marketplace: Live Departure Board |
| `NH_API_KEY` | National Highways: Road and Lane Closures |
| `TICKETMASTER_KEY` | Ticketmaster Discovery API |
| `FOOTBALL_DATA_KEY` | football-data.org |
| `BODS_API_KEY` | Bus Open Data Service (optional) |

Ticketmaster: read the open points about its terms at the top of `auto/src_ticketmaster.py` before adding
that key. Its terms do not clearly allow keeping event names in a public file.

## If something goes wrong

- A feed that fails keeps its last good rows and the others carry on. Once a day the job checks whether
  any feed has been failing for over a day. If so, or if a run fails outright, it opens an issue in this
  repository called **Update data needs a look** (GitHub then notifies the owner). Only one is open at a
  time; close it once things are right.
- `auto/state.json` records which rows are automatic. **Never delete or empty it.** If it is damaged, restore
  the last good copy: `git checkout <an earlier commit> -- auto/state.json`.
- A row that is exactly the same as an automatic row is treated as automatic. To pin a row by hand, word it
  a little differently.
- To take an automatic row out, remove it from `data.json` in the usual way. The updater notices and keeps
  it out for as long as the feed keeps saying the same thing.
- To see what a run would do without saving, use **Actions > Update data > Run workflow** and tick
  **Look only**. Leave the "since" box empty.
- If **Actions** shows no run of **Update data** in the last hour, press **Run workflow** once (leave every
  box as it is). That starts the chain again.

## Trying things by hand

    python3 -m unittest discover -s auto -t . -p "test_*.py"     # all tests, no network
    python3 -m auto.run --group all --dry-run                    # real feeds, writes nothing
    python3 -m auto.try_source auto.src_nh_planned NhPlanned     # one feed by itself

## Credits

- Contains public sector information licensed under the
  [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/):
  GOV.UK (bank holidays), National Highways (road closures), Bus Open Data Service, Department for
  Transport, with Transport for Greater Manchester (tram disruption).
- Football kick-off times: data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0.
- Show listings are read once a day from each venue's own public what's-on page: Manchester Central,
  The Warehouse Project, Albert Hall Manchester, The Bridgewater Hall, Stockport Plaza, Parr Hall
  (Culture Warrington), King George's Hall (Blackburn with Darwen venues) and Sale Sharks.
- When their keys are added: rail disruption data from National Rail Enquiries and Rail Delivery Group;
  Powered by National Highways' Transport Data Feeds; event data from Ticketmaster; football data provided
  by the Football-Data.org API.

All of this is provided as is. Times and closures can change at short notice, so check with the
operator before relying on them.
