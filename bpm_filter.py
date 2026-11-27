#!/usr/bin/env python3
"""
Filter an Apple Music library by tempo (BPM) to build a running playlist.

Two modes:
  lookup : find the tempo of every track of the iPhone export (Deezer public
           API by default, optionally GetSongBPM) and write
           bibliotheque_bpm.csv (whole library + tempo).
  filter : filter bibliotheque_bpm.csv on a cadence range (steps per minute)
           and write reserve.csv (tracks to import into the playlist).

The GetSongBPM key is never hardcoded: pass it with --key or the
GETSONGBPM_KEY environment variable. Deezer needs no key.

Examples:
  python3 bpm_filter.py lookup bibliotheque.csv                      # Deezer
  GETSONGBPM_KEY=xxxx python3 bpm_filter.py lookup bibliotheque.csv --source both
  python3 bpm_filter.py filter bibliotheque_bpm.csv --min 165 --max 175

Tempo data: Deezer (https://www.deezer.com) and GetSongBPM (https://getsongbpm.com).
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


def best_match(data, title, artist):
    """GetSongBPM: pick the result whose artist and title match best."""
    if not data or not isinstance(data.get("search"), list):
        return None
    best, best_score = None, -1
    for item in data["search"]:
        score = match_score(item.get("title", ""), (item.get("artist") or {}).get("name", ""), title, artist)
        if score > best_score:
            best, best_score = item, score
    # require at least an artist match to avoid homonyms
    if best is None or best_score < 2:
        return None
    try:
        tempo = float(best.get("tempo"))
    except (TypeError, ValueError):
        return None
    if tempo <= 0:
        return None
    return {"tempo": tempo, "matched_title": best.get("title", ""),
            "matched_artist": (best.get("artist") or {}).get("name", ""), "source": "getsongbpm"}


def getsongbpm_lookup(key, title, artist, delay):
    res = best_match(api_search(key, title, main_artist(artist)), title, artist)
    if res is None and clean_title(title) != title:
        time.sleep(delay)
        res = best_match(api_search(key, clean_title(title), main_artist(artist)), title, artist)
    return res


# ---------- Deezer (public API, no key; quota ~50 requests / 5 s) ----------
DEEZER_URL = "https://api.deezer.com"


def deezer_get(path, params=None, retries=5):
    url = DEEZER_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"User-Agent": "running-bpm-playlist/1.0"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            time.sleep(2 ** attempt)
            continue
        err = data.get("error") if isinstance(data, dict) else None
        if err:
            if err.get("code") == 4:  # quota exceeded
                time.sleep(5)
                continue
            return None
        return data
    return None


def deezer_lookup(title, artist):
    artist_main, title_clean = main_artist(artist), clean_title(title)
    queries = [f'artist:"{artist_main}" track:"{title_clean}"', f"{artist_main} {title_clean}"]
    for q in queries:
        data = deezer_get("/search", {"q": q, "limit": 10})
        candidates = (data or {}).get("data") or []
        scored = sorted(((match_score(c.get("title", ""), (c.get("artist") or {}).get("name", ""), title, artist), c)
                         for c in candidates), key=lambda x: -x[0])
        for score, cand in scored[:3]:
            if score < 3:  # artist + at least a partial title match
                break
            track = deezer_get(f"/track/{cand['id']}")
            bpm = (track or {}).get("bpm") or 0
            if bpm and bpm > 0:
                return {"tempo": float(bpm), "matched_title": cand.get("title", ""),
                        "matched_artist": (cand.get("artist") or {}).get("name", ""), "source": "deezer"}
        if scored and scored[0][0] >= 3:
            return None  # found the track but Deezer has no tempo for it
    return None


# ---------- commands ----------
def resolved(entry):
    """First non-empty result in the cache entry (Deezer first, then GetSongBPM)."""
    for src in ("deezer", "getsongbpm"):
        if (entry or {}).get(src):
            return entry[src]
    return None


def cmd_lookup(args):
    tracks = read_export(args.input)
    sources = ["deezer", "getsongbpm"] if args.source == "both" else [args.source]
    if "getsongbpm" in sources and not args.key:
        sys.exit("Missing GetSongBPM API key (--key or GETSONGBPM_KEY environment variable).")
    cache = {}
    if os.path.exists(args.cache):
        with open(args.cache, encoding="utf-8") as f:
            cache = json.load(f)

    for src in sources:
        # query a source only for tracks without a tempo yet and never asked to this source
        todo = [t for t in tracks
                if resolved(cache.get(f"{t['name']}|{t['artist']}")) is None
                and src not in (cache.get(f"{t['name']}|{t['artist']}") or {})]
        print(f"[{src}] {len(todo)} tracks to query.")
        delay = args.delay if args.delay is not None else (0.25 if src == "deezer" else 1.3)
        for i, t in enumerate(todo, 1):
            k = f"{t['name']}|{t['artist']}"
            if src == "deezer":
                res = deezer_lookup(t["name"], t["artist"])
            else:
                res = getsongbpm_lookup(args.key, t["name"], t["artist"], delay)
            cache.setdefault(k, {})[src] = res
            if i % 25 == 0 or i == len(todo):
                with open(args.cache, "w", encoding="utf-8") as f:
                    json.dump(cache, f, ensure_ascii=False)
                print(f"  {i}/{len(todo)}")
            time.sleep(delay)

    found = 0
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Nom", "Artiste", "Album", "Durée", "BPM", "Titre trouvé", "Artiste trouvé", "Source"])
        for t in tracks:
            r = resolved(cache.get(f"{t['name']}|{t['artist']}"))
            if r:
                found += 1
            w.writerow([t["name"], t["artist"], t["album"], t["duration"],
                        f"{r['tempo']:.0f}" if r else "", r["matched_title"] if r else "",
                        r["matched_artist"] if r else "", r["source"] if r else ""])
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

    pl = sub.add_parser("lookup", help="look up the tempo of every track")
    pl.add_argument("input", help="iPhone Shortcut export (Name;Artist;Album;Duration)")
    pl.add_argument("--source", choices=["deezer", "getsongbpm", "both"], default="deezer",
                    help="deezer (no key), getsongbpm (key required) or both (Deezer, then GetSongBPM for misses)")
    pl.add_argument("--key", default=os.environ.get("GETSONGBPM_KEY"),
                    help="GetSongBPM API key (default: GETSONGBPM_KEY env variable)")
    pl.add_argument("--output", default="bibliotheque_bpm.csv")
    pl.add_argument("--cache", default="bpm_cache.json")
    pl.add_argument("--delay", type=float, default=None,
                    help="pause between tracks in seconds (default: 0.25 Deezer, 1.3 GetSongBPM)")

    pf = sub.add_parser("filter", help="keep tracks within a cadence range")
    pf.add_argument("input", help="bibliotheque_bpm.csv")
    pf.add_argument("--min", type=float, required=True, help="min steps per minute")
    pf.add_argument("--max", type=float, required=True, help="max steps per minute")
    pf.add_argument("--no-half", action="store_true", help="exclude half-tempo tracks")
    pf.add_argument("--output", default="reserve.csv")

    args = p.parse_args()
    if args.cmd == "lookup":
        cmd_lookup(args)
    else:
        cmd_filter(args)


if __name__ == "__main__":
    main()
