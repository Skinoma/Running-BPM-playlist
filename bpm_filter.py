#!/usr/bin/env python3
"""
Filter an Apple Music library by tempo (BPM) to build a running playlist.

Two modes:
  lookup : query the GetSongBPM API for every track of the iPhone export
           and write bibliotheque_bpm.csv (whole library + tempo).
  filter : filter bibliotheque_bpm.csv on a cadence range (steps per minute)
           and write reserve.csv (tracks to import into the playlist).

The API key is never hardcoded: pass it with --key or the GETSONGBPM_KEY
environment variable.

Examples:
  GETSONGBPM_KEY=xxxx python3 bpm_filter.py lookup bibliotheque.csv
  python3 bpm_filter.py filter bibliotheque_bpm.csv --min 165 --max 175

Tempo data: GetSongBPM (https://getsongbpm.com).
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

API_URL = "https://api.getsong.co/search/"  # rate limit: 3000 requests/hour


# ---------- helpers ----------
def norm(s: str) -> str:
    """Normalise a string to compare titles/artists."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title(title: str) -> str:
    """Strip suffixes that hurt the search (remaster, live, feat...)."""
    t = re.sub(r"\s*[\(\[][^\)\]]*(remaster|live|version|edit|mix|feat|ft\.|mono|stereo|deluxe|bonus)[^\)\]]*[\)\]]",
               "", title, flags=re.I)
    t = re.sub(r"\s+-\s+.*(remaster|live|version|edit|mix|mono|stereo).*$", "", t, flags=re.I)
    t = re.sub(r"\s+(feat\.|ft\.|featuring)\s+.*$", "", t, flags=re.I)
    return t.strip()


def main_artist(artist: str) -> str:
    return re.split(r"\s*(,|&| feat\.| ft\.| featuring | x )\s*", artist or "", maxsplit=1, flags=re.I)[0].strip()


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


# ---------- API ----------
def api_search(key, title, artist, retries=4):
    lookup = f"song:{title} artist:{artist}" if artist else f"song:{title}"
    url = API_URL + "?" + urllib.parse.urlencode({"type": "both", "lookup": lookup})
    req = urllib.request.Request(url, headers={"User-Agent": "running-bpm-playlist/1.0",
                                               "X-API-KEY": key})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503):
                time.sleep(2 ** attempt * 2)
                continue
            if e.code in (401, 403):
                sys.exit(f"API error {e.code}: invalid or rejected key.")
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(2 ** attempt)
    return None


def best_match(data, title, artist):
    """Pick the result whose artist and title match best."""
    if not data or not isinstance(data.get("search"), list):
        return None
    na, nt = norm(main_artist(artist)), norm(clean_title(title))
    best, best_score = None, -1
    for item in data["search"]:
        it_artist = norm((item.get("artist") or {}).get("name", ""))
        it_title = norm(item.get("title", ""))
        score = 0
        if na and (na == it_artist or na in it_artist or it_artist in na):
            score += 2
        if nt and nt == it_title:
            score += 2
        elif nt and (nt in it_title or it_title in nt):
            score += 1
        if score > best_score:
            best, best_score = item, score
    # require at least an artist match to avoid homonyms
    if best is None or best_score < 2:
        return None
    try:
        tempo = float(best.get("tempo"))
    except (TypeError, ValueError):
        return None
    return {"tempo": tempo, "matched_title": best.get("title", ""),
            "matched_artist": (best.get("artist") or {}).get("name", "")}


# ---------- commands ----------
def cmd_lookup(args):
    tracks = read_export(args.input)
    cache = {}
    if os.path.exists(args.cache):
        with open(args.cache, encoding="utf-8") as f:
            cache = json.load(f)
    todo = [t for t in tracks if f"{t['name']}|{t['artist']}" not in cache]
    print(f"{len(tracks)} tracks, {len(tracks) - len(todo)} cached, {len(todo)} to query.")

    for i, t in enumerate(todo, 1):
        k = f"{t['name']}|{t['artist']}"
        res = best_match(api_search(args.key, t["name"], main_artist(t["artist"])), t["name"], t["artist"])
        if res is None and clean_title(t["name"]) != t["name"]:
            time.sleep(args.delay)
            res = best_match(api_search(args.key, clean_title(t["name"]), main_artist(t["artist"])),
                             t["name"], t["artist"])
        cache[k] = res
        if i % 25 == 0 or i == len(todo):
            with open(args.cache, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False)
            print(f"  {i}/{len(todo)}")
        time.sleep(args.delay)

    found = 0
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Nom", "Artiste", "Album", "Durée", "BPM", "Titre trouvé", "Artiste trouvé"])
        for t in tracks:
            r = cache.get(f"{t['name']}|{t['artist']}")
            if r:
                found += 1
            w.writerow([t["name"], t["artist"], t["album"], t["duration"],
                        f"{r['tempo']:.0f}" if r else "", r["matched_title"] if r else "",
                        r["matched_artist"] if r else ""])
    print(f"Tempo found for {found}/{len(tracks)} tracks -> {args.output}")


def cmd_filter(args):
    lo, hi = args.min, args.max
    kept = []
    with open(args.input, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            try:
                bpm = float(row["BPM"])
            except (ValueError, KeyError, TypeError):
                continue
            in_range = lo <= bpm <= hi
            in_half = (not args.no_half) and lo / 2 <= bpm <= hi / 2
            if in_range or in_half:
                kept.append((row["Nom"], row["Artiste"], bpm, "x2" if in_half and not in_range else ""))
    kept.sort(key=lambda x: x[2] * (2 if x[3] else 1))
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        for name, artist, _, _ in kept:
            w.writerow([name, artist])
    half = "" if args.no_half else f" (incl. half tempo {lo / 2:g}-{hi / 2:g})"
    print(f"{len(kept)} tracks between {lo:g} and {hi:g} SPM{half} -> {args.output}")
    for name, artist, bpm, tag in kept:
        print(f"  {bpm:5.0f} {tag:2} {artist} - {name}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("lookup", help="look up the tempo of every track via GetSongBPM")
    pl.add_argument("input", help="iPhone Shortcut export (Name;Artist;Album;Duration)")
    pl.add_argument("--key", default=os.environ.get("GETSONGBPM_KEY"),
                    help="API key (default: GETSONGBPM_KEY env variable)")
    pl.add_argument("--output", default="bibliotheque_bpm.csv")
    pl.add_argument("--cache", default="bpm_cache.json")
    pl.add_argument("--delay", type=float, default=1.3,
                    help="pause between requests in seconds (API limit: 3000/hour)")

    pf = sub.add_parser("filter", help="keep tracks within a cadence range")
    pf.add_argument("input", help="bibliotheque_bpm.csv")
    pf.add_argument("--min", type=float, required=True, help="min steps per minute")
    pf.add_argument("--max", type=float, required=True, help="max steps per minute")
    pf.add_argument("--no-half", action="store_true", help="exclude half-tempo tracks")
    pf.add_argument("--output", default="reserve.csv")

    args = p.parse_args()
    if args.cmd == "lookup":
        if not args.key:
            sys.exit("Missing API key (--key or GETSONGBPM_KEY environment variable).")
        cmd_lookup(args)
    else:
        cmd_filter(args)


if __name__ == "__main__":
    main()
