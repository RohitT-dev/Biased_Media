"""Legal reference corpus: split the Constitution / Acts into Article- or Section-level chunks for retrieval.

Input is plain text (convert PDFs first, e.g. `pdftotext -layout constitution.pdf constitution.txt`).
Headings like "21. Protection of life and personal liberty.—" or "153A. Promoting enmity…" start a new chunk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A numbered provision at the start of a line: "21.", "21A.", "370.", "153A." followed by a capitalised heading.
_HEADING = re.compile(r"^\s{0,6}(\d{1,3}[A-Z]{0,3})\.\s+(?=[A-Zऀ-ॿ\[(“\"])", re.M)
MAX_CHARS = 2000


@dataclass(frozen=True)
class LegalChunk:
    ref: str
    text: str


def chunk_legal_text(text: str, kind: str) -> list[LegalChunk]:
    """Split into provisions. `kind` = constitution → "Article N", anything else → "Section N"."""
    label = "Article" if kind == "constitution" else "Section"
    text = text.replace("\r\n", "\n")
    # Keep only real provision headings; numbered sub-clauses ("2. Nothing in clause (1)…") stay inside the
    # provision above them (a number far below the running maximum is a sub-clause, not a new Article/Section).
    accepted = []
    last_num = 0
    for m in _HEADING.finditer(text):
        base = int(re.match(r"\d+", m.group(1)).group())  # type: ignore[union-attr]
        if base + 5 < last_num:
            continue
        last_num = max(last_num, base)
        accepted.append(m)
    chunks: list[LegalChunk] = []
    for i, m in enumerate(accepted):
        end = accepted[i + 1].start() if i + 1 < len(accepted) else len(text)
        body = re.sub(r"[ \t]+", " ", text[m.start() : end]).strip()
        body = re.sub(r"\n{3,}", "\n\n", body)
        ref = f"{label} {m.group(1)}"
        if len(body) <= MAX_CHARS:
            chunks.append(LegalChunk(ref, body))
        else:
            for part, piece in enumerate(_split(body, MAX_CHARS), start=1):
                chunks.append(LegalChunk(f"{ref} (part {part})", piece))
    return _merge_duplicates(chunks)


def _split(body: str, size: int) -> list[str]:
    paras = body.split("\n")
    out: list[str] = []
    cur = ""
    for p in paras:
        if len(cur) + len(p) + 1 > size and cur:
            out.append(cur.strip())
            cur = ""
        while len(p) > size:  # very long paragraph
            out.append(p[:size])
            p = p[size:]
        cur += p + "\n"
    if cur.strip():
        out.append(cur.strip())
    return out


def _merge_duplicates(chunks: list[LegalChunk]) -> list[LegalChunk]:
    """The same number can appear twice (e.g. table of contents + body). Keep the longest text per ref."""
    best: dict[str, LegalChunk] = {}
    order: list[str] = []
    for c in chunks:
        if c.ref not in best:
            order.append(c.ref)
            best[c.ref] = c
        elif len(c.text) > len(best[c.ref].text):
            best[c.ref] = c
    return [best[r] for r in order]
