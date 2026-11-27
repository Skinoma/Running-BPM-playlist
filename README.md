# Running-BPM-playlist

Build an Apple Music running playlist from your own library, keeping only the tracks whose tempo matches your target running cadence (steps per minute).

Tempo data provided by [Deezer](https://www.deezer.com) and [GetSongBPM](https://getsongbpm.com).

## How it works

Three files, kept together (e.g. in an iCloud Drive folder *Running BPM*):

| File | Content |
|---|---|
| `library.csv` | Your Apple Music library, exported from the iPhone with a Shortcut (`Name;Artist;Album;Duration`) |
| `bpm_db.json` | Tempo database, reused across runs |
| `playlist.csv` | `Name;Artist` of the tracks matching your cadence range, imported back with a Shortcut |

1. **Export** the library from the iPhone → `library.csv`.
2. **Update**: the script looks up the tempo of the tracks not yet in `bpm_db.json` (Deezer public API, optionally GetSongBPM) and writes `playlist.csv` for the cadence range. Half-tempo tracks (e.g. 82–88 BPM for 165–175 SPM, one step per beat at double time) are included by default.
3. **Import** `playlist.csv` into an Apple Music playlist with a second Shortcut.

Only new tracks (or tracks no source has been asked about yet) are queried, so after the first run an update takes seconds. Changing the cadence range never calls an API.

## Requirements

- Python 3.8+ (standard library only)
- Optional: a free GetSongBPM API key: <https://getsongbpm.com/api> (a backlink to getsongbpm.com is required — this README is it)

## Usage

Run from the folder containing `library.csv` and `bpm_db.json`:

```bash
# Usual command: update the database and write playlist.csv for 165–175 SPM
python3 bpm_filter.py update

# Another cadence range, without half-tempo tracks
python3 bpm_filter.py update --min 170 --max 180 --no-half

# Also ask GetSongBPM for the tracks Deezer has no tempo for
# (API key from the environment — never hardcode it)
export GETSONGBPM_KEY=your_key        # or: cp .env.example .env and source it
python3 bpm_filter.py update --source both

# Ask the sources again for tracks that had no tempo
python3 bpm_filter.py update --retry-missing
```

Lower-level commands: `lookup` (database only, `--csv view.csv` for a readable view) and `filter` (playlist only, `--library library.csv` to keep only tracks still in the library). See `python3 bpm_filter.py <command> --help`.

Rate limits are respected automatically: Deezer allows about 50 requests per 5 s (the script pauses and retries on quota errors); GetSongBPM allows 3000 requests/hour (1.3 s between tracks by default, see `--delay`).

## iOS Shortcuts

Create the folder **iCloud Drive › Running BPM** first.

### Export the library → `library.csv`
1. **Find Music** (optional *Genre* filter, no limit)
2. **Repeat with Each** → **Text**: `[Title];[Artist];[Album];[Duration]` (properties of *Repeat Item*)
3. **Combine Text** (*Repeat Results*) with *New Lines*
4. **Set Name** of *Combined Text* to `library.csv`
5. **Save File**: *Ask Where to Save* off, subpath `Running BPM/`, *Overwrite If File Exists* on

### Import `playlist.csv` into a playlist
Create (or empty) a playlist such as *Running* in the Music app first, then:
1. **Get File** from folder *Shortcuts › Running BPM*, path `playlist.csv` (or *Show Document Picker*)
2. **Get Text from Input** → **Split Text** by *New Lines*
3. **Repeat with Each** → **Split Text** (*Repeat Item*) by custom `;`
4. **Get Item from List**: *First Item* → **Set Variable** `Title`; *Item At Index 2* → **Set Variable** `Artist`
5. **Find Music** where *Title is* `Title` and *Artist contains* `Artist`, limit 1
6. **Add to Playlist**

## Limitations

Tempos come from databases, not from audio analysis: some tracks won't be found (Deezer has no tempo for part of its catalogue), and some values may be off by a few BPM or confuse half/double tempo.

## Privacy

Your library export, playlist (`*.csv`), tempo database (`bpm_db.json`) and `.env` are git-ignored. No API key or personal data is stored in this repository.
