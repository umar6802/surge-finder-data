# Surge finder data

`data.json` holds the places, usual quiet-down times, events and travel notes shown at https://surge-finder.netlify.app. The page reads it each time it opens.

Crowd sizes are guesses. Nothing here comes from Uber. No personal data, passwords or keys belong in this repo.

## Automatic updates

Parts of `data.json` are refreshed automatically from official feeds (trams, motorway closures, football
kick-offs, some venue listings, bank holidays). The scripts, the rules they follow and the data credits
are in [`auto/README.md`](auto/README.md).
