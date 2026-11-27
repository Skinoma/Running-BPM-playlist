# Agent instructions — Running BPM playlist

Instructions for an AI assistant (Claude, ChatGPT, Codex, Cursor, …) helping a user build a running playlist with this repository. They are tool-agnostic: adapt "send the file" / "run the command" to whatever your environment allows.

## Goal

From the user's Apple Music library, keep the tracks whose tempo matches their running cadence (steps per minute, SPM) and produce `playlist.csv`, which an iOS Shortcut imports into an Apple Music playlist.

Default range: **165–175 SPM**, half-tempo tracks included (82.5–87.5 BPM: one step per beat at double time). Ask the user for their cadence if they know it (a running watch shows it); 160–180 is typical for easy running.

## Files

| File | Who produces it | Content |
|---|---|---|
| `library.csv` | user (iOS Shortcut *Export*) | `Name;Artist;Album;Duration`, one track per line, no header |
| `bpm_db.json` | `bpm_filter.py` | tempo database reused across runs — the user must keep it |
| `playlist.csv` | `bpm_filter.py` | `Name;Artist` of the selected tracks |

The user typically stores the three files together (e.g. iCloud Drive › *Running BPM*). If you cannot reach that storage, ask the user to send `library.csv` and `bpm_db.json` (if they have one), and give back the updated `bpm_db.json` and `playlist.csv` to save there, replacing the old ones.

## Workflow

1. **Get the inputs.** A recent `library.csv`, plus `bpm_db.json` from a previous run if it exists. If only the cadence range changes, `bpm_db.json` alone is enough (use `filter`).
2. **Run** (Python 3.8+, standard library only, needs outbound HTTPS to `api.deezer.com` and `api.reccobeats.com`):
   - usual case: `python3 bpm_filter.py update` (or `--min X --max Y`, `--no-half`, `-v` to list tracks);
   - range only, no API call: `python3 bpm_filter.py filter --min X --max Y --library library.csv -v`;
   - retry tracks without tempo: `python3 bpm_filter.py update --retry-missing`.
   A first run on ~1,000 tracks takes a few minutes (Deezer quota); later runs only process new tracks.
3. **Report**: tracks matched, tracks with a tempo, number of tracks selected, and the selected list sorted by tempo.
4. **Deliver** `bpm_db.json` and `playlist.csv` and remind the user to save them (replacing the old ones).
5. **Import**: the user runs the *Import* Shortcut (see README). They should empty the target playlist first to avoid duplicates.

If the user doesn't have the Shortcuts yet, point them to the links or the step-by-step instructions in the README.

## Rules

- Never commit personal data: `*.csv` and `bpm_db.json` are git-ignored on purpose.
- Tempos come from databases (Deezer, ReccoBeats), not from audio analysis: some tracks are missing, and half/double tempo confusions happen — the half-tempo option covers most of them.
- Music should not make the runner speed up: on easy runs, pace or heart-rate alerts matter more than the beat.
