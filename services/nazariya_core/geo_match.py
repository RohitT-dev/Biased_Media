"""Match district names across datasets (NCRB, JJM, PMGSY, Census…) to our geo_units.

Government datasets spell districts differently and many UP districts were renamed. NCRB also reports police
units (commissionerates, GRP) rather than revenue districts. This resolver handles all of that and reports what
it could not match instead of guessing.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field

# Groups of names that refer to the same UP district (old names, alternate spellings, LGD vs DataMeet).
# Matching works whichever spelling our geo_units happen to use.
UP_EQUIVALENTS: list[tuple[str, ...]] = [
    ("prayagraj", "allahabad"),
    ("ayodhya", "faizabad"),
    ("bhadohi", "sant ravidas nagar", "sant ravidas nagar bhadohi", "bhadohi sant ravidas nagar"),
    ("amroha", "jyotiba phule nagar", "j p nagar", "jp nagar"),
    ("kasganj", "kanshiram nagar", "kanshi ram nagar"),
    ("shamli", "prabuddh nagar", "prabudh nagar"),
    ("hapur", "panchsheel nagar"),
    ("sambhal", "bhim nagar"),
    ("amethi", "chhatrapati shahuji maharaj nagar", "csm nagar"),
    ("hathras", "mahamaya nagar"),
    ("kanpur dehat", "ramabai nagar"),
    ("kanpur nagar", "kanpur"),
    ("kheri", "lakhimpur kheri", "lakhimpur"),
    ("gautam buddha nagar", "gautam budh nagar", "gautambuddha nagar", "gautam buddh nagar", "g b nagar", "noida"),
    ("sant kabir nagar", "sant kabeer nagar"),
    ("kushinagar", "kushi nagar", "padrauna"),
    ("mahrajganj", "maharajganj"),
    ("bara banki", "barabanki"),
    ("siddharthnagar", "siddharth nagar"),
    ("rae bareli", "raebareli", "rae bareilly"),
    ("shrawasti", "shravasti", "sravasti"),
]

# NCRB police units → revenue district. Commissionerate figures are added to their district.
POLICE_UNITS: dict[str, str] = {
    "lucknow commissionerate": "lucknow",
    "lucknow commr": "lucknow",
    "kanpur commissionerate": "kanpur nagar",
    "kanpur commr": "kanpur nagar",
    "kanpur nagar commissionerate": "kanpur nagar",
    "varanasi commissionerate": "varanasi",
    "varanasi commr": "varanasi",
    "prayagraj commissionerate": "prayagraj",
    "prayagraj commr": "prayagraj",
    "agra commissionerate": "agra",
    "agra commr": "agra",
    "ghaziabad commissionerate": "ghaziabad",
    "ghaziabad commr": "ghaziabad",
    "gautam buddh nagar commissionerate": "gautam buddha nagar",
    "gautam buddha nagar commissionerate": "gautam buddha nagar",
    "gautambuddh nagar commr": "gautam buddha nagar",
}

# Rows that are not districts at all (skip silently, but count them).
NON_DISTRICT = re.compile(r"^(total|grand total|grp|g r p|railway|crime branch|cid|stf|ats|eow|state total|district total)\b")

_SUFFIXES = re.compile(r"\b(district|distt|dist|rural|urban|city)\b")


def normalise(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode() or name
    s = s.lower().replace("&", " and ")
    s = re.sub(r"\(.*?\)", " ", s)  # "Bhadohi (Sant Ravidas Nagar)" → handled by alias on the other form too
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _variants(name: str) -> list[str]:
    n = normalise(name)
    inside = re.findall(r"\((.*?)\)", name)
    out = [n, _SUFFIXES.sub(" ", n).strip(), n.replace(" ", "")]
    out += [normalise(i) for i in inside]
    return [re.sub(r"\s+", " ", v).strip() for v in out if v]


@dataclass
class MatchReport:
    matched: dict[str, str] = field(default_factory=dict)   # source name → geo_unit_id
    unmatched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)        # totals, GRP, …


class DistrictResolver:
    """Resolve source district names to geo_unit ids for one state."""

    def __init__(self, districts: dict[str, str], extra_aliases: dict[str, str] | None = None) -> None:
        """`districts`: {district name as in geo_units: geo_unit_id}. `extra_aliases`: {alias: district name}."""
        self.by_norm: dict[str, str] = {}
        for name, gid in districts.items():
            for v in _variants(name):
                self.by_norm.setdefault(v, gid)
        self.groups: dict[str, tuple[str, ...]] = {}
        for group in UP_EQUIVALENTS:
            norm_group = tuple(normalise(g) for g in group)
            for g in norm_group:
                self.groups[g] = norm_group
        # Police units and admin-added aliases point one way: alias → district name.
        for alias, target in {**POLICE_UNITS, **(extra_aliases or {})}.items():
            t = normalise(target)
            self.groups[normalise(alias)] = self.groups.get(t, (t,))
        self.report = MatchReport()

    def resolve(self, source_name: str) -> str | None:
        raw = (source_name or "").strip()
        if not raw:
            return None
        n = normalise(raw)
        if NON_DISTRICT.match(n):
            self.report.skipped.append(raw)
            return None
        for v in _variants(raw):
            gid = self._lookup(v)
            if gid:
                self.report.matched[raw] = gid
                return gid
        close = difflib.get_close_matches(n, list(self.by_norm), n=1, cutoff=0.88)
        if close:
            gid = self.by_norm[close[0]]
            self.report.matched[raw] = gid
            return gid
        self.report.unmatched.append(raw)
        return None

    def _lookup(self, v: str) -> str | None:
        if v in self.by_norm:
            return self.by_norm[v]
        group = self.groups.get(v) or self.groups.get(_SUFFIXES.sub(" ", v).strip())
        for name in group or ():
            gid = self.by_norm.get(name) or self.by_norm.get(name.replace(" ", ""))
            if gid:
                return gid
        return None


def is_state_row(name: str, state_names: tuple[str, ...] = ("uttar pradesh", "up", "u p")) -> bool:
    return normalise(name) in state_names
