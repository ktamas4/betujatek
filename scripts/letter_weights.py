#!/usr/bin/env python3
"""Starting- and ending-letter weights for Betűjáték.

The weights are the share of Hungarian dictionary headwords that start or
end with each letter of the game's alphabet: 40 letters, including the
digraphs and the trigraph DZS, without Q, W, X or Y.

Corpus
  Magyar Ispell 1.9 hunspell dictionary (hu_HU.dic), the headword list
  shipped with LibreOffice.
  Commit 74b6ae2a2df22fd9d6e253f0391ac3a67cb7b3f8 (2025-12-16,
  "Hungarian dictionary v1.9") in
  https://github.com/LibreOffice/dictionaries
  Upstream license: MPL-2.0 OR LGPL-3.0-or-later.
  This script does not redistribute the word list. It downloads the pinned
  file, counts letters, and writes only the aggregate weights.

Kept
  Lowercase headwords (lemmas / stems). Proper names and capitalized
  acronyms are left out because the dictionary stores them with a capital.

Excluded
  tokens with a digit or punctuation, leading or trailing hyphen,
  abbreviations and unit symbols with no vowel (tv, sms, kg, cm, …),
  single-letter tokens, and words that use Q, W, X or a Y that is not
  the Hungarian digraph GY / LY / NY / TY (geminated GGY / LLY / NNY / TTY
  included). Loanwords whose Y only looks like a digraph (city, penny,
  grizzly, assembly, and the pennys banknote adjectives) are removed too;
  magyarispell marks that Y with a middle dot (ci-t·y, pen-n·y).

Orthography
  Multi-character letters are one letter, longest match first
  (dzs before dz, sz before s). A geminated digraph (ssz, ccs, ggy, …)
  is that same letter, so rossz ends in SZ and fröccs ends in CS.
  Hyphenated compounds are split on the hyphen first, so a boundary
  cannot glue two letters into a digraph.

Sampling
  The app draws the starting letter and the ending letter independently
  with these counts, then redraws when that pair never occurs or when it
  repeats the previous pair. Redrawing the empty pairs changes any
  letter's share by well under a tenth of a percentage point.

Usage
  python3 scripts/letter_weights.py
  python3 scripts/letter_weights.py --write
  python3 scripts/letter_weights.py --check
  python3 scripts/letter_weights.py --simulate 200000
"""

from __future__ import annotations

import argparse
import base64
import random
import sys
import unicodedata
import urllib.request
from collections import Counter
from pathlib import Path

COMMIT = "74b6ae2a2df22fd9d6e253f0391ac3a67cb7b3f8"
CORPUS_DATE = "2025-12-16"
CORPUS_VERSION = "Magyar Ispell 1.9"
DIC_URL = (
    "https://raw.githubusercontent.com/LibreOffice/dictionaries/"
    f"{COMMIT}/hu_HU/hu_HU.dic"
)
CACHE = Path(f"/tmp/betujatek-hu-dic-{COMMIT[:12]}/hu_HU.dic")
ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.html"

LETTERS = (
    "A Á B C CS D DZ DZS E É F G GY H I Í J K L LY M N NY O Ó Ö Ő "
    "P R S SZ T TY U Ú Ü Ű V Z ZS"
).split()
LETTER_SET = set(LETTERS)
MULTI = ["dzs", "cs", "dz", "gy", "ly", "ny", "sz", "ty", "zs"]
GEMINATES = [
    ("ddzs", "dzs"),
    ("ccs", "cs"),
    ("ggy", "gy"),
    ("lly", "ly"),
    ("nny", "ny"),
    ("ssz", "sz"),
    ("tty", "ty"),
    ("zzs", "zs"),
    ("ddz", "dz"),
]
SINGLE = set("aábcdeéfghiíjklmnoóöőprstuúüűvz")
VOWELS = set("aáeéiíoóöőuúüű")
# magyarispell hyphenates these with a middle dot, so the Y is not GY/LY/NY/TY.
FOREIGN_Y = {"city", "intercity", "penny", "grizzly", "assembly", "pennynyi"}

TOKEN_TESTS = {
    "csalán": ("CS", "N"),
    "szél": ("SZ", "L"),
    "dzsungel": ("DZS", "L"),
    "dzéta": ("DZ", "A"),
    "kovács": ("K", "CS"),
    "bridzs": ("B", "DZS"),
    "rozs": ("R", "ZS"),
    "meggy": ("M", "GY"),
    "fröccs": ("F", "CS"),
    "hattyú": ("H", "Ú"),
    "hosszú": ("H", "Ú"),
    "lány": ("L", "NY"),
    "osztály": ("O", "LY"),
    "gólya": ("G", "A"),
    "tyúk": ("TY", "K"),
    "zsák": ("ZS", "K"),
    "őz": ("Ő", "Z"),
    "ágy": ("Á", "GY"),
    "egy": ("E", "GY"),
    "nyár": ("NY", "R"),
    "száz": ("SZ", "Z"),
    "császár": ("CS", "R"),
    "dzsessz": ("DZS", "SZ"),
    "össz": ("Ö", "SZ"),
    "edz": ("E", "DZ"),
    "könny": ("K", "NY"),
    "annyi": ("A", "I"),
    "rossz": ("R", "SZ"),
    "pénz": ("P", "Z"),
    "tavasz": ("T", "SZ"),
    "bársony": ("B", "NY"),
    "ország": ("O", "G"),
    "szittyó": ("SZ", "Ó"),
    "pongyola": ("P", "A"),
    "észak-déli": ("É", "I"),
    "ablak": ("A", "K"),
    "függöny": ("F", "NY"),
    "szesz": ("SZ", "SZ"),
    "szép": ("SZ", "P"),
    "nagy": ("N", "GY"),
    "jó": ("J", "Ó"),
    "éppennyi": ("É", "I"),
    "hogy": ("H", "GY"),
}

MUST_KEEP = [
    "ablak", "kovács", "dzsungel", "bridzs", "tyúk", "lyuk", "zsák", "rossz",
    "meggy", "fröccs", "szép", "nagy", "jó", "hosszú", "egy", "edz", "pedz",
    "éppennyi", "hogy", "és", "nem", "alma",
]
MUST_DROP = [
    "penny", "city", "intercity", "grizzly", "assembly", "whisky", "extra",
    "taxi", "tv", "sms", "félpennys", "kg", "pdf", "a", "ő", "qwerty",
]


def tokenize(word: str) -> list[str] | None:
    """Split one hyphen-free piece into the game's letters."""
    w = unicodedata.normalize("NFC", word.lower())
    for src, dst in GEMINATES:
        w = w.replace(src, dst)
    letters: list[str] = []
    i = 0
    while i < len(w):
        for digraph in MULTI:
            if w.startswith(digraph, i):
                letters.append(digraph.upper())
                i += len(digraph)
                break
        else:
            ch = w[i]
            up = ch.upper()
            if ch not in SINGLE or up not in LETTER_SET:
                return None
            letters.append(up)
            i += 1
    return letters


def letters_of(word: str) -> list[str] | None:
    """First and last letter come from a real hyphen boundary, not a glued digraph."""
    if "-" in word:
        pieces: list[str] = []
        for part in word.split("-"):
            if not part:
                return None
            tok = tokenize(part)
            if not tok:
                return None
            pieces.extend(tok)
        return pieces
    return tokenize(word)


def foreign_qwxy(word: str) -> bool:
    w = unicodedata.normalize("NFC", word.lower())
    if any(c in w for c in "qwx"):
        return True
    for pat in ("ggy", "lly", "nny", "tty", "gy", "ly", "ny", "ty"):
        w = w.replace(pat, "")
    return "y" in w


def foreign_y_lookalike(word: str) -> bool:
    low = word.lower()
    return low in FOREIGN_Y or low.endswith("pennys")


def has_vowel(word: str) -> bool:
    return any(ch in VOWELS for ch in word.lower())


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "betujatek-letter-weights"})
    last: Exception | None = None
    for _ in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 — retry transient network errors
            last = exc
    raise RuntimeError(f"failed to download {url}: {last}")


def ensure_dic() -> Path:
    if CACHE.exists() and CACHE.stat().st_size > 100_000:
        return CACHE
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_bytes(fetch(DIC_URL))
    return CACHE


def load_words(path: Path) -> tuple[dict[str, tuple[str, str]], Counter]:
    words: dict[str, tuple[str, str]] = {}
    skipped: Counter = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.isdigit() or raw.startswith("#"):
            continue
        stem = raw.split("\t", 1)[0].split("/", 1)[0].strip()
        if not stem:
            continue
        if any(ch.isupper() for ch in stem):
            skipped["capitalized"] += 1
            continue
        if any(ch.isdigit() for ch in stem) or any(ch in stem for ch in " .·'’/_\\,+!?%&:;=@#*()"):
            skipped["punct-or-digit"] += 1
            continue
        if stem.startswith("-") or stem.endswith("-") or "--" in stem:
            skipped["affix-hyphen"] += 1
            continue
        low = unicodedata.normalize("NFC", stem.lower())
        if foreign_y_lookalike(low):
            skipped["foreign-y"] += 1
            continue
        if foreign_qwxy(low.replace("-", "")):
            skipped["foreign-qwxy"] += 1
            continue
        if not has_vowel(low.replace("-", "")):
            skipped["abbreviation"] += 1
            continue
        letters = letters_of(low)
        if not letters:
            skipped["bad-character"] += 1
            continue
        if len(letters) < 2:
            skipped["single-letter"] += 1
            continue
        if low in words:
            skipped["duplicate"] += 1
            continue
        words[low] = (letters[0], letters[-1])
    return words, skipped


def compute(words: dict[str, tuple[str, str]]) -> dict:
    n = len(words)
    start = [0] * 40
    end = [0] * 40
    index = {let: i for i, let in enumerate(LETTERS)}
    pair_count: Counter = Counter()
    bits = bytearray(200)
    for a, b in words.values():
        i, j = index[a], index[b]
        start[i] += 1
        end[j] += 1
        pair_count[(i, j)] += 1
        k = i * 40 + j
        bits[k >> 3] |= 1 << (k & 7)
    p_zero = 0.0
    for i in range(40):
        for j in range(40):
            if pair_count[(i, j)] == 0:
                p_zero += (start[i] / n) * (end[j] / n)
    z = 1.0 - p_zero
    max_start, max_start_letter = 0.0, ""
    max_end, max_end_letter = 0.0, ""
    for i, let in enumerate(LETTERS):
        marg = sum((start[i] / n) * (end[j] / n) for j in range(40) if pair_count[(i, j)]) / z
        diff = 100.0 * (marg - start[i] / n)
        if abs(diff) > abs(max_start):
            max_start, max_start_letter = diff, let
    for j, let in enumerate(LETTERS):
        marg = sum((start[i] / n) * (end[j] / n) for i in range(40) if pair_count[(i, j)]) / z
        diff = 100.0 * (marg - end[j] / n)
        if abs(diff) > abs(max_end):
            max_end, max_end_letter = diff, let
    return {
        "n": n,
        "start": start,
        "end": end,
        "bits": bytes(bits),
        "b64": base64.b64encode(bytes(bits)).decode("ascii"),
        "pairs": len(pair_count),
        "zero_pairs": 1600 - len(pair_count),
        "p_zero": p_zero,
        "max_start_pp": max_start,
        "max_start_letter": max_start_letter,
        "max_end_pp": max_end,
        "max_end_letter": max_end_letter,
        "pair_count": pair_count,
    }


def render_block(stats: dict) -> str:
    def rows(counts: list[int]) -> str:
        lines = []
        row: list[str] = []
        for let, count in zip(LETTERS, counts):
            row.append(f"/*{let}*/{count}")
            if len(row) == 8:
                lines.append("  " + ",".join(row) + ",")
                row = []
        if row:
            lines.append("  " + ",".join(row) + ",")
        return "[\n" + "\n".join(lines) + "\n]"

    comment = (
        "/* Kezdő- és végbetű-súlyok: Magyar Ispell 1.9 címszavai\n"
        f"   (LibreOffice hu_HU.dic, commit {COMMIT[:12]}, {CORPUS_DATE}).\n"
        f"   N={stats['n']} kisbetűs címszó. Kihagyva: tulajdonnevek, mozaikszók,\n"
        "   mértékegységek, számok és a Q/W/X/Y idegen írásmód.\n"
        "   SW / EW: hány szó kezdődik, illetve végződik az adott betűvel.\n"
        "   A többjegyű betűk (DZS, CS, DZ, GY, LY, NY, SZ, TY, ZS) egy betűnek\n"
        "   számítanak, a hosszú alakjuk is (ssz = SZ, ccs = CS).\n"
        "   VB: 40×40 bitmaszk, 1 ha a (kezdő, végső) pár legalább egy szóban él.\n"
        f"   A független húzás {100 * stats['p_zero']:.3f}%-a ilyen üres pár;\n"
        "   ezeket újrasorsoljuk. A legnagyobb eltolás kezdő "
        f"{stats['max_start_letter']} {abs(stats['max_start_pp']):.3f} és végső "
        f"{stats['max_end_letter']} {abs(stats['max_end_pp']):.3f} százalékpont.\n"
        "   Újragenerálás: python3 scripts/letter_weights.py --check\n"
        "*/"
    )
    return (
        f"{comment}\n"
        f"const SW={rows(stats['start'])};\n"
        f"const EW={rows(stats['end'])};\n"
        f'const VB=Uint8Array.from(atob("{stats["b64"]}"),c=>c.charCodeAt(0));\n'
    )


def patch_index(stats: dict, check_only: bool) -> None:
    html = INDEX.read_text(encoding="utf-8")
    start = html.find("// LETTER-WEIGHTS-START\n")
    end = html.find("// LETTER-WEIGHTS-END")
    if start < 0 or end < 0 or end < start:
        raise SystemExit("index.html is missing LETTER-WEIGHTS markers")
    inner_start = start + len("// LETTER-WEIGHTS-START\n")
    updated = html[:inner_start] + render_block(stats) + html[end:]
    if check_only:
        if updated != html:
            raise SystemExit("index.html letter weights do not match the corpus; run --write")
        print("index.html matches the corpus weights")
        return
    if updated != html:
        INDEX.write_text(updated, encoding="utf-8")
        print(f"updated {INDEX}")
    else:
        print("index.html already up to date")


def self_test_tokenizer() -> None:
    failed = 0
    for word, expected in TOKEN_TESTS.items():
        letters = letters_of(word)
        got = (letters[0], letters[-1]) if letters else None
        if got != expected:
            failed += 1
            print(f"tokenizer fail {word}: {got} full={letters} expected={expected}", file=sys.stderr)
    if failed:
        raise SystemExit(f"{failed} tokenizer tests failed")
    if not foreign_qwxy("szexizmus") or not foreign_qwxy("whisky") or not foreign_qwxy("boy"):
        raise SystemExit("foreign-letter filter failed")
    if foreign_qwxy("gyakorlat") or foreign_qwxy("könny") or foreign_qwxy("city"):
        raise SystemExit("foreign-letter filter rejected a word it should keep or misread city")
    if not foreign_y_lookalike("city") or not foreign_y_lookalike("félpennys"):
        raise SystemExit("foreign-y lookalike list failed")
    if foreign_y_lookalike("éppennyi") or foreign_y_lookalike("lány"):
        raise SystemExit("foreign-y lookalike list ate a Hungarian word")


def self_test_corpus(words: dict[str, tuple[str, str]], stats: dict) -> None:
    for word in MUST_KEEP:
        if word not in words:
            raise SystemExit(f"expected headword missing: {word}")
        letters = letters_of(word)
        assert letters is not None
        if words[word] != (letters[0], letters[-1]):
            raise SystemExit(f"stored letters differ for {word}: {words[word]}")
    for word in MUST_DROP:
        if word in words:
            raise SystemExit(f"expected headword to be filtered out: {word}")
    if sum(stats["start"]) != stats["n"] or sum(stats["end"]) != stats["n"]:
        raise SystemExit("weights do not sum to N")
    raw = base64.b64decode(stats["b64"])
    if raw != stats["bits"] or len(raw) != 200:
        raise SystemExit("bitmask roundtrip failed")
    index = {let: i for i, let in enumerate(LETTERS)}
    if stats["end"][index["Ö"]] != 0:
        raise SystemExit("Ö unexpectedly ends a headword")
    if words["bridzs"] != ("B", "DZS") or words["dzsungel"] != ("DZS", "L"):
        raise SystemExit("digraph headword letters are wrong")
    if words["edz"] != ("E", "DZ") or words["hosszú"] != ("H", "Ú"):
        raise SystemExit("edz/hosszú letters are wrong")
    for (i, j), count in stats["pair_count"].items():
        k = i * 40 + j
        if count and ((raw[k >> 3] >> (k & 7)) & 1) != 1:
            raise SystemExit(f"missing mask bit for {LETTERS[i]}-{LETTERS[j]}")
    print(f"self-test ok ({stats['n']} headwords, {stats['pairs']} occurring pairs)")


def simulate(stats: dict, samples: int) -> None:
    rng = random.SystemRandom()
    start, end = stats["start"], stats["end"]
    raw = stats["bits"]
    n = stats["n"]

    def bit(i: int, j: int) -> int:
        k = i * 40 + j
        return (raw[k >> 3] >> (k & 7)) & 1

    def pick(weights: list[int]) -> int:
        total = sum(weights)
        x = rng.randrange(total)
        for i, weight in enumerate(weights):
            if x < weight:
                return i
            x -= weight
        return len(weights) - 1

    seen_s = [0] * 40
    seen_e = [0] * 40
    invalid = 0
    last = None
    for _ in range(samples):
        chosen = None
        repeat = None
        for _try in range(64):
            i, j = pick(start), pick(end)
            if not bit(i, j):
                continue
            if (i, j) != last:
                chosen = (i, j)
                break
            repeat = (i, j)
        pair = chosen or repeat
        if pair is None or not bit(*pair):
            invalid += 1
            continue
        seen_s[pair[0]] += 1
        seen_e[pair[1]] += 1
        last = pair
    if invalid:
        raise SystemExit(f"simulation produced {invalid} invalid pairs")
    worst = 0.0
    worst_desc = ""
    for label, seen, weights in (("start", seen_s, start), ("end", seen_e, end)):
        for i, let in enumerate(LETTERS):
            target = 100.0 * weights[i] / n
            got = 100.0 * seen[i] / samples
            diff = abs(got - target)
            if weights[i] == 0 and seen[i]:
                raise SystemExit(f"{label} {let} has weight 0 but was drawn")
            if target >= 1.0 and diff > 0.45:
                raise SystemExit(
                    f"{label} {let} off by {diff:.3f} pp (target {target:.3f}, got {got:.3f})"
                )
            if diff > worst:
                worst = diff
                worst_desc = f"{label} {let} {diff:.3f} pp"
    print(f"simulation ok: {samples} draws, 0 invalid pairs, largest gap {worst_desc}")


def print_report(stats: dict, skipped: Counter) -> None:
    n = stats["n"]
    print(f"\nCorpus: {CORPUS_VERSION} ({CORPUS_DATE}, {COMMIT[:12]})")
    print(f"Headwords counted: {n}")
    print(f"Skipped: {dict(skipped)}")
    print(f"Observed pairs: {stats['pairs']} / 1600  (zero pairs: {stats['zero_pairs']})")
    print(f"P(independent draw is a zero pair) = {100 * stats['p_zero']:.3f}%")
    print(
        "Largest rejection shift: "
        f"start {stats['max_start_letter']} {stats['max_start_pp']:+.3f} pp, "
        f"end {stats['max_end_letter']} {stats['max_end_pp']:+.3f} pp"
    )

    def show(title: str, counts: list[int]) -> None:
        print(f"\n{title}")
        order = sorted(range(40), key=lambda i: -counts[i])
        for i in order:
            c = counts[i]
            print(f"  {LETTERS[i]:4} {c:6} {100 * c / n:7.3f}%")

    show("Starting letters", stats["start"])
    show("Ending letters", stats["end"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="embed weights in index.html")
    parser.add_argument("--check", action="store_true", help="check index.html against the corpus")
    parser.add_argument("--simulate", type=int, metavar="N", help="draw N samples and compare")
    args = parser.parse_args()

    self_test_tokenizer()
    words, skipped = load_words(ensure_dic())
    stats = compute(words)
    self_test_corpus(words, stats)
    print_report(stats, skipped)
    if args.simulate:
        simulate(stats, args.simulate)
    if args.write:
        patch_index(stats, check_only=False)
    if args.check:
        patch_index(stats, check_only=True)


if __name__ == "__main__":
    main()
