# Running-BPM-playlist

Build an Apple Music running playlist from your own library, keeping only the tracks whose tempo matches your target running cadence (steps per minute).

Tempo data provided by [Deezer](https://www.deezer.com) and [GetSongBPM](https://getsongbpm.com).

## How it works

1. **Export** your Apple Music library from the iPhone with a Shortcut (`Name;Artist;Album;Duration`, one track per line).
2. **Look up** the tempo of every track with the Deezer public API (no key), optionally completed by the GetSongBPM API → `bibliotheque_bpm.csv`.
3. **Filter** on a cadence range (e.g. 165–175 SPM). Half-tempo tracks (e.g. 82–88 BPM, one step per beat at double time) are included by default → `reserve.csv`.
4. **Import** `reserve.csv` into an Apple Music playlist with a second Shortcut (or a service such as TuneMyMusic).

Once `bibliotheque_bpm.csv` exists, you can re-filter on any other cadence range without calling the API again.

## Requirements

- Python 3.8+ (standard library only)
- Optional: a free GetSongBPM API key: <https://getsongbpm.com/api> (a backlink to getsongbpm.com is required — this README is it)

## Usage

```bash
# 1. Look up tempos with Deezer — no key needed
python3 bpm_filter.py lookup bibliotheque.csv

# Optional: complete the tracks Deezer has no tempo for with GetSongBPM
# (API key from the environment — never hardcode it)
export GETSONGBPM_KEY=your_key        # or: cp .env.example .env and source it
python3 bpm_filter.py lookup bibliotheque.csv --source both

# 2. Keep tracks for a 165–175 steps/min cadence (reads bpm_db.json, no API call)
python3 bpm_filter.py filter --min 165 --max 175

# Only tracks still in the current library, without half-tempo tracks
python3 bpm_filter.py filter --min 165 --max 175 --library bibliotheque.csv --no-half
```

### Tempo database (`bpm_db.json`)

Every result is stored in `bpm_db.json`, including "no tempo found" per source. On the next run with a fresh library export, only **new tracks** (and tracks no source has been asked about yet) are queried, so an update takes seconds instead of an hour. `--retry-missing` asks the sources again for the tracks that had no tempo. Keep this file somewhere safe between runs (it is git-ignored).

Rate limits are respected automatically: Deezer allows about 50 requests per 5 s (the script pauses and retries on quota errors); GetSongBPM allows 3000 requests/hour (1.3 s between tracks by default, see `--delay`).

## iOS Shortcuts

### Export the library → `bibliotheque.csv`
1. **Find Music** (optional Genre filter, no limit)
2. **Repeat with Each** → **Text**: `[Name];[Artist];[Album];[Duration]` (properties of *Repeat Item*)
3. **Combine Text** with *New Lines*
4. **Save File** → iCloud Drive, `bibliotheque.csv`

### Import `reserve.csv` into a playlist
Create an empty playlist (e.g. *Réserve Course*) first, then:
1. **Get File** `reserve.csv` → **Split Text** by *New Lines*
2. **Repeat with Each** → **Split Text** by `;` → **Get Item from List** 1 (name) and 2 (artist)
3. **Find Music** where *Name is* [name] and *Artist contains* [artist], limit 1
4. **Add to Playlist**

## Limitations

Tempos come from databases, not from audio analysis: some tracks won't be found (Deezer has no tempo for part of its catalogue), and some values may be off by a few BPM or confuse half/double tempo.

## Privacy

Your library exports, results (`*.csv`), cache and `.env` are git-ignored. No API key or personal data is stored in this repository.
