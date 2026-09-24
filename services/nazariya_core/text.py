"""Text utilities: language guess, excerpts, MinHash near-duplicate signatures (stdlib only)."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_WS = re.compile(r"\s+")
_WORD = re.compile(r"\w+", re.UNICODE)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

MINHASH_PERMUTATIONS = 64
_MERSENNE = (1 << 61) - 1
# Deterministic permutation coefficients derived from a fixed seed.
_COEFFS = [
    (
        int.from_bytes(hashlib.sha256(f"a{i}".encode()).digest()[:8], "big") % _MERSENNE | 1,
        int.from_bytes(hashlib.sha256(f"b{i}".encode()).digest()[:8], "big") % _MERSENNE,
    )
    for i in range(MINHASH_PERMUTATIONS)
]


def clean_whitespace(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFC", text)).strip()


def guess_lang(text: str) -> str:
    """Cheap script-based guess: 'hi' if mostly Devanagari letters, else 'en'. Real lang-id can replace this."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "und"
    deva = sum(1 for c in letters if _DEVANAGARI.match(c))
    return "hi" if deva / len(letters) > 0.3 else "en"


def excerpt(text: str, limit: int = 280) -> str:
    """Short public excerpt, cut on a word boundary. Full text never leaves the private column."""
    t = clean_whitespace(text)
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",;:—-") + "…"


def shingles(text: str, k: int = 5) -> set[str]:
    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def minhash(text: str) -> list[int]:
    sh = shingles(text)
    if not sh:
        return [0] * MINHASH_PERMUTATIONS
    hashes = [int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "big") for s in sh]
    sig = []
    for a, b in _COEFFS:
        sig.append(min((a * h + b) % _MERSENNE for h in hashes) & 0x7FFFFFFF)  # fits Postgres int4
    return sig


def minhash_similarity(a: list[int], b: list[int]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(1 for x, y in zip(a, b, strict=True) if x == y) / len(a)
