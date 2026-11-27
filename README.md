# Running-BPM-playlist

Build an Apple Music running playlist from your own library, keeping only the tracks whose tempo matches your target running cadence (steps per minute).

Tempo data provided by [Deezer](https://www.deezer.com) and [ReccoBeats](https://reccobeats.com). No API key needed.

## How it works

Three files, kept together (e.g. in an iCloud Drive folder *Running BPM*):

| File | Content |
|---|---|
| `library.csv` | Your Apple Music library, exported from the iPhone with a Shortcut (`Name;Artist;Album;Duration`) |
| `bpm_db.json` | Tempo database, reused across runs |
| `playlist.csv` | `Name;Artist` of the tracks matching your cadence range, imported back with a Shortcut |

For every track not yet in the database:
1. **Deezer** search matches the track (title + artist) and returns its **ISRC** — and a tempo for part of the catalogue.
2. **ReccoBeats** returns Spotify-style audio features, including the tempo, for these ISRCs (in batches).
3. ReccoBeats' tempo is used first, Deezer's as a fallback.

Then `playlist.csv` is written for the cadence range. Half-tempo tracks (e.g. 82–88 BPM for 165–175 SPM, one step per beat at double time) are included by default.

Deezer requests run in parallel just under its quota (50 requests / 5 s): a first run on ~1,000 tracks takes a few minutes; later runs only process new tracks. Changing the cadence range never calls an API.

## Requirements

Python 3.8+ (standard library only).

## Usage

Run from the folder containing `library.csv` and `bpm_db.json`:

```bash
# Usual command: update the database and write playlist.csv for 165–175 SPM
python3 bpm_filter.py update

# Another cadence range, without half-tempo tracks, listing the selected tracks
python3 bpm_filter.py update --min 170 --max 180 --no-half -v

# Ask the sources again for tracks that have no tempo yet
python3 bpm_filter.py update --retry-missing

# Readable view of the whole library with both tempos and ISRCs
python3 bpm_filter.py lookup --csv view.csv
```

Lower-level commands: `lookup` (database only) and `filter` (playlist only, `--library library.csv` to keep only tracks still in the library). See `python3 bpm_filter.py <command> --help`.

## Using it with an AI assistant

You don't need to run Python yourself: give this repository to an AI assistant that can run code, along with your `library.csv` (and `bpm_db.json` from a previous run), and ask for a running playlist at your cadence.

- [`AGENTS.md`](AGENTS.md) describes the workflow for any assistant (ChatGPT, Codex, Cursor, …).
- Claude picks it up automatically through [`CLAUDE.md`](CLAUDE.md) and the skill in [`.claude/skills/running-bpm-playlist`](.claude/skills/running-bpm-playlist/SKILL.md).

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

Tempos come from databases, not from your audio files: a few tracks won't be matched, and tempo detection sometimes reports half or double the musical tempo (e.g. 85 instead of 170) — which the half-tempo option accounts for.

## Privacy

Your library export, playlist (`*.csv`) and tempo database (`bpm_db.json`) are git-ignored. No personal data is stored in this repository.
