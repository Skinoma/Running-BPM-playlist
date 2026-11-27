#!/usr/bin/env python3
"""
Filter an Apple Music library by tempo (BPM) to build a running playlist.

Files (all kept together, e.g. in an iCloud Drive folder):
  library.csv  : iPhone Shortcut export, Name;Artist;Album;Duration
  bpm_db.json  : tempo database, reused across runs
  playlist.csv : Name;Artist of the tracks matching the cadence range

How tempos are found (no API key needed):
  1. Deezer search matches each track (title + artist) and returns its ISRC
     and, for part of the catalogue, a tempo.
  2. ReccoBeats returns Spotify-style audio features (tempo) by ISRC, in batches.
  ReccoBeats' tempo is preferred; Deezer's is the fallback.

Commands:
  update : lookup + filter in one go (the usual command)
  lookup : add new tracks of the export to bpm_db.json
  filter : write playlist.csv for a cadence range, without calling any API

Later runs only query tracks that are new to the database.

Examples:
  python3 bpm_filter.py update                          # 165-175 SPM
  python3 bpm_filter.py update --min 170 --max 180 --no-half
  python3 bpm_filter.py filter --min 160 --max 170 --library library.csv

Tempo data: Deezer (https://www.deezer.com) and ReccoBeats (https://reccobeats.com).
"""
import argparse
import csv
import json
import os
import re
import statistics
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed

USER_AGENT = "running-bpm-playlist/2.0 (+https://github.com/Skinoma/Running-BPM-playlist)"
DEEZER_URL = "https://api.deezer.com"
RECCOBEATS_URL = "https://api.reccobeats.com/v1/audio-features"
DB_VERSION = 2


# ---------- text helpers ----------
def norm(s: str) -> str:
    """Normalise a string to compare titles/artists."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title(title: str) -> str:
    """Strip suffixes that hurt the search (remaster, live, feat...)."""
    t = re.sub(r"\s*[\(\[][^\)\]]*(remaster|live|version|edit|mix|feat|ft\.|mono|stereo|deluxe|bonus|explicit)"
               r"[^\)\]]*[\)\]]", "", title or "", flags=re.I)
    t = re.sub(r"\s+-\s+.*(remaster|live|version|edit|mix|mono|stereo).*$", "", t, flags=re.I)
    t = re.sub(r"\s+(feat\.|ft\.|featuring)\s+.*$", "", t, flags=re.I)
    return t.strip()


def main_artist(artist: str) -> str:
    return re.split(r"\s*(,|&| feat\.| ft\.| featuring | x | and )\s*", artist or "",
                    maxsplit=1, flags=re.I)[0].strip()


def match_score(cand_title, cand_artist, title, artist):
    """2 points for an artist match, up to 2 for a title match."""
    na, nt = norm(main_artist(artist)), norm(clean_title(title))
    ca, ct = norm(cand_artist), norm(clean_title(cand_title))
    score = 0
    if na and ca and (na == ca or na in ca or ca in na):
        score += 2
    if nt and nt == ct:
        score += 2
    elif nt and ct and (nt in ct or ct in nt):
        score += 1
    return score


def read_export(path):
    """Read the iPhone Shortcut export: Name;Artist;Album;Duration (header optional)."""
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for i, row in enumerate(csv.reader(f, delimiter=";")):
            if not row or not row[0].strip():
                continue
            if i == 0 and norm(row[0]) in ("nom", "name", "titre", "title"):
                continue
            row += [""] * (4 - len(row))
            rows.append({"name": row[0].strip(), "artist": row[1].strip(),
                         "album": row[2].strip(), "duration": row[3].strip()})
    return rows


# ---------- HTTP ----------
class RateLimiter:
    """Thread-safe sliding window: at most `limit` calls per `period` seconds."""

    def __init__(self, limit, period):
        self.limit, self.period = limit, period
        self.calls = deque()
        self.lock = threading.Lock()

    def wait(self):
        while True:
            with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] >= self.period:
                    self.calls.popleft()
                if len(self.calls) < self.limit:
                    self.calls.append(now)
                    return
                sleep_for = self.period - (now - self.calls[0])
            time.sleep(max(sleep_for, 0.01))


DEEZER_LIMIT = RateLimiter(45, 5.0)        # Deezer quota: 50 requests / 5 s
RECCOBEATS_LIMIT = RateLimiter(10, 1.0)    # undocumented: stay gentle


def get_json(url, limiter, retries=5):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(retries):
        limiter.wait()
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(2 ** attempt)
            continue
        err = data.get("error") if isinstance(data, dict) else None
        if err:
            if isinstance(err, dict) and err.get("code") == 4:  # Deezer quota exceeded
                time.sleep(5)
                continue
            return None
        return data
    return None


# ---------- Deezer: match the track, get ISRC (+ tempo when known) ----------
def deezer_match(title, artist):
    """Return {"id","isrc","tempo","matched_title","matched_artist"} or None if no match."""
    artist_main, title_clean = main_artist(artist), clean_title(title)
    queries = [f'artist:"{artist_main}" track:"{title_clean}"', f"{artist_main} {title_clean}"]
    for q in queries:
        data = get_json(f"{DEEZER_URL}/search?" + urllib.parse.urlencode({"q": q, "limit": 10}), DEEZER_LIMIT)
        candidates = (data or {}).get("data") or []
        best = max(candidates, default=None, key=lambda c: match_score(
            c.get("title", ""), (c.get("artist") or {}).get("name", ""), title, artist))
        if best is None or match_score(best.get("title", ""), (best.get("artist") or {}).get("name", ""),
                                       title, artist) < 3:  # artist + at least a partial title match
            continue
        track = get_json(f"{DEEZER_URL}/track/{best['id']}", DEEZER_LIMIT) or {}
        bpm = track.get("bpm") or 0
        return {"id": best["id"], "isrc": track.get("isrc"),
                "tempo": float(bpm) if bpm and bpm > 0 else None,
                "matched_title": best.get("title", ""),
                "matched_artist": (best.get("artist") or {}).get("name", "")}
    return None


# ---------- ReccoBeats: tempo by ISRC, in batches ----------
def reccobeats_tempos(isrcs, batch_size=40):
    """Return {isrc: tempo} for the ISRCs ReccoBeats knows."""
    result = {}
    isrcs = list(dict.fromkeys(i for i in isrcs if i))
    for start in range(0, len(isrcs), batch_size):
        batch = isrcs[start:start + batch_size]
        data = get_json(f"{RECCOBEATS_URL}?ids={','.join(batch)}", RECCOBEATS_LIMIT) or {}
        found = {}
        for item in data.get("content") or []:
            if item.get("isrc") and item.get("tempo"):
                found.setdefault(item["isrc"].upper(), []).append(float(item["tempo"]))
        for isrc, tempos in found.items():
            result[isrc] = round(statistics.median(tempos), 1)
        print(f"  reccobeats {min(start + batch_size, len(isrcs))}/{len(isrcs)}")
    return result


# ---------- tempo database ----------
# bpm_db.json = {"version": 2, "tracks": {"<name>|<artist>": {
#     "name", "artist", "album", "duration",
#     "deezer": {id, isrc, tempo, matched_title, matched_artist} | null (no match),
#     "reccobeats": {"tempo": float} | null (unknown ISRC)}}}
# A missing source key means "not asked yet".
def track_key(name, artist):
    return f"{name}|{artist}"


def load_db(path):
    if not os.path.exists(path):
        return {"version": DB_VERSION, "tracks": {}}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "tracks" not in data:  # legacy bpm_cache.json
        data = {"version": 1, "tracks": {k: dict(v or {}) for k, v in data.items()}}
    if data.get("version", 1) < DB_VERSION:  # v1 had no ISRC: keep metadata, query again
        meta = ("name", "artist", "album", "duration")
        data = {"version": DB_VERSION,
                "tracks": {k: {m: e[m] for m in meta if m in e} for k, e in data["tracks"].items()}}
    return data


def save_db(db, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def resolved(entry):
    """Tempo to use: ReccoBeats first, then Deezer. Returns (tempo, source) or (None, None)."""
    entry = entry or {}
    if entry.get("reccobeats") and entry["reccobeats"].get("tempo"):
        return entry["reccobeats"]["tempo"], "reccobeats"
    if entry.get("deezer") and entry["deezer"].get("tempo"):
        return entry["deezer"]["tempo"], "deezer"
    return None, None


# ---------- commands ----------
def cmd_lookup(args):
    tracks = read_export(args.input)
    db = load_db(args.db)
    entries = db["tracks"]

    new = 0
    for t in tracks:  # register / refresh track metadata
        k = track_key(t["name"], t["artist"])
        if k not in entries:
            new += 1
        entries.setdefault(k, {}).update(
            {"name": t["name"], "artist": t["artist"], "album": t["album"], "duration": t["duration"]})
    keys = list(dict.fromkeys(track_key(t["name"], t["artist"]) for t in tracks))
    known = sum(1 for k in keys if resolved(entries[k])[0])
    print(f"{len(keys)} tracks in export: {new} new, {known} already with a tempo.")

    # 1. Deezer match (parallel, rate limited)
    todo = [k for k in keys if "deezer" not in entries[k]
            or (args.retry_missing and resolved(entries[k])[0] is None)]
    print(f"[deezer] {len(todo)} tracks to match.")
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(deezer_match, entries[k]["name"], entries[k]["artist"]): k for k in todo}
        for fut in as_completed(futures):
            k = futures[fut]
            try:
                entries[k]["deezer"] = fut.result()
            except Exception as e:  # keep going; the track will be retried next run
                print(f"  ! {k}: {e}", file=sys.stderr)
            entries[k].pop("reccobeats", None)  # new match -> ask ReccoBeats again
            done += 1
            if done % 100 == 0 or done == len(todo):
                save_db(db, args.db)
                print(f"  deezer {done}/{len(todo)}")

    # 2. ReccoBeats tempo by ISRC (batched)
    todo = [k for k in keys if (entries[k].get("deezer") or {}).get("isrc")
            and ("reccobeats" not in entries[k] or (args.retry_missing and not entries[k]["reccobeats"]))]
    print(f"[reccobeats] {len(todo)} ISRCs to query.")
    if todo:
        tempos = reccobeats_tempos([entries[k]["deezer"]["isrc"].upper() for k in todo])
        for k in todo:
            tempo = tempos.get(entries[k]["deezer"]["isrc"].upper())
            entries[k]["reccobeats"] = {"tempo": tempo} if tempo else None
    db["version"] = DB_VERSION
    save_db(db, args.db)

    found = sum(1 for k in keys if resolved(entries[k])[0])
    matched = sum(1 for k in keys if entries[k].get("deezer"))
    print(f"Matched {matched}/{len(keys)} tracks, tempo known for {found}/{len(keys)} -> {args.db}")

    if args.csv:  # optional human-readable view
        with open(args.csv, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Name", "Artist", "Album", "BPM", "Source", "ReccoBeats", "Deezer",
                        "ISRC", "Matched title", "Matched artist"])
            for k in keys:
                e = entries[k]
                tempo, src = resolved(e)
                dz, rb = e.get("deezer") or {}, e.get("reccobeats") or {}
                w.writerow([e["name"], e["artist"], e.get("album", ""),
                            f"{tempo:.0f}" if tempo else "", src or "",
                            f"{rb['tempo']:.0f}" if rb.get("tempo") else "",
                            f"{dz['tempo']:.0f}" if dz.get("tempo") else "",
                            dz.get("isrc") or "", dz.get("matched_title", ""), dz.get("matched_artist", "")])
        print(f"CSV view -> {args.csv}")


def cmd_filter(args):
    lo, hi = args.min, args.max
    in_library = None
    if args.library:  # keep only tracks still present in the current library export
        in_library = {track_key(t["name"], t["artist"]) for t in read_export(args.library)}
    kept = []
    for k, e in load_db(args.db)["tracks"].items():
        tempo, _ = resolved(e)
        if not tempo or not e.get("name") or (in_library is not None and k not in in_library):
            continue
        in_range = lo <= tempo <= hi
        in_half = (not args.no_half) and lo / 2 <= tempo <= hi / 2
        if in_range or in_half:
            kept.append((e["name"], e["artist"], tempo, "x2" if in_half and not in_range else ""))
    kept.sort(key=lambda x: x[2] * (2 if x[3] else 1))
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        for name, artist, _, _ in kept:
            w.writerow([name, artist])
    half = "" if args.no_half else f" (incl. half tempo {lo / 2:g}-{hi / 2:g})"
    print(f"{len(kept)} tracks between {lo:g} and {hi:g} SPM{half} -> {args.output}")
    if args.verbose:
        for name, artist, bpm, tag in kept:
            print(f"  {bpm:5.0f} {tag:2} {artist} - {name}")


# ---------- CLI ----------
def add_db_arg(parser):
    parser.add_argument("--db", "--cache", dest="db", default="bpm_db.json",
                        help="tempo database, reused across runs (default: bpm_db.json)")


def add_lookup_args(parser):
    parser.add_argument("input", nargs="?", default="library.csv",
                        help="iPhone Shortcut export Name;Artist;Album;Duration (default: library.csv)")
    parser.add_argument("--retry-missing", action="store_true",
                        help="query again the tracks that have no tempo yet")
    parser.add_argument("--workers", type=int, default=8, help="parallel Deezer requests (default: 8)")
    parser.add_argument("--csv", help="also write a CSV view of the export with tempos")


def add_filter_args(parser):
    parser.add_argument("--min", type=float, default=165, help="min steps per minute (default: 165)")
    parser.add_argument("--max", type=float, default=175, help="max steps per minute (default: 175)")
    parser.add_argument("--no-half", action="store_true", help="exclude half-tempo tracks")
    parser.add_argument("--output", default="playlist.csv", help="playlist file (default: playlist.csv)")
    parser.add_argument("-v", "--verbose", action="store_true", help="list the selected tracks")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pu = sub.add_parser("update", help="lookup + filter in one go (usual command)")
    add_lookup_args(pu)
    add_db_arg(pu)
    add_filter_args(pu)

    pl = sub.add_parser("lookup", help="add new tracks of a library export to the tempo database")
    add_lookup_args(pl)
    add_db_arg(pl)

    pf = sub.add_parser("filter", help="write the playlist for a cadence range from the database")
    add_db_arg(pf)
    pf.add_argument("--library", help="library export: keep only tracks still in it")
    add_filter_args(pf)

    args = p.parse_args()
    if args.cmd == "lookup":
        cmd_lookup(args)
    elif args.cmd == "filter":
        cmd_filter(args)
    else:
        cmd_lookup(args)
        args.library = args.input  # playlist limited to tracks of the current export
        cmd_filter(args)


if __name__ == "__main__":
    main()
