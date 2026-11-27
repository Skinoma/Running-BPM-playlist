---
name: running-bpm-playlist
description: Build an Apple Music running playlist filtered on a cadence range (steps per minute) from the user's library export, using bpm_filter.py in this repository.
---

# Running BPM playlist

Follow the workflow in `AGENTS.md` at the root of this repository — it is the single source of truth, shared with non-Claude assistants.

In short:
1. Get `library.csv` (and `bpm_db.json` from a previous run, if any) from the user.
2. Run `python3 bpm_filter.py update` (default 165–175 SPM; `--min/--max`, `--no-half`, `-v`). For a large first run, run it in the background.
3. Report matched tracks, tracks with a tempo and the selected list; send back `bpm_db.json` and `playlist.csv`.
4. Point the user to the iOS Shortcuts in `README.md` to export the library and import the playlist.
