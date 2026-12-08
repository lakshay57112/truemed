"""Load and clean the four public sources TrueMed connects.

1. Brands     data/raw/indian_medicine_brands.csv.gz   Indian Medicine Dataset (A-Z Medicine Dataset of India)
2. Bans       data/raw/cdsco_banned_fdcs.csv            CDSCO lists of FDCs prohibited under Section 26A
3. Generics   data/raw/pmbjp_products.json              Jan Aushadhi (PMBJP) product and MRP list
4. Ceilings   data/raw/nppa_*.pdf                       NPPA ceiling-price notifications (NLEM 2022 / 2015)

Every source is reduced to the same canonical salt names (truemed.medlib), so a
brand, a banned combination, a Jan Aushadhi generic and a ceiling price can be
joined through shared (:Salt) nodes in the graph.

The NPPA and PMBJP parsing below is adapted from bill-lens scripts/build_data.py
(MIT License, Copyright (c) 2026 satanrayshe). See NOTICE.md.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .medlib import clean_salt, form_class, make_key, strength_tokens

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"

# Dosage forms that can stand in for each other when comparing prices or bans.
FORM_GROUP = {
    "tab": "oral_solid", "cap": "oral_solid",
    "tab_mr": "oral_solid_mr", "cap_mr": "oral_solid_mr",
    "liquid": "oral_liquid", "drops": "oral_liquid",
    "inj": "injection", "topical": "topical", "eye_ear": "eye_ear",
    "inhal": "inhalation", "supp": "suppository", "powder": "powder", "other": "other",
}

COMP_RE = re.compile(r"^(.+?)\s*\((.*)\)\s*$")


def form_group(form: str | None) -> str | None:
    return FORM_GROUP.get(form) if form else None


def parse_component(text: str):
    """'Paracetamol (650mg)' -> ('paracetamol', '650mg'); 'Methylcobalamin (NA)' -> ('methylcobalamin', '')."""
    text = (text or "").strip()
    if not text:
        return None
    m = COMP_RE.match(text)
    if m:
        name, inner = m.group(1), m.group(2)
    else:
        name, inner = text, ""
    st = strength_tokens(inner)
    salt = clean_salt(name)
    if not salt:
        return None
    return salt, (st[0] if st else "")


def parse_pack(label: str) -> dict:
    t = (label or "").lower()
    m = re.search(r"of (\d+)\s*(tablet|capsule|tab|cap|softgel|suppositor|pessar|lozenge|sachet|respule|rotacap|transcap)", t)
    if m:
        return {"count": int(m.group(1))}
    m = re.search(r"of (\d+(?:\.\d+)?)\s*ml\b", t)
    if m:
        return {"ml": float(m.group(1))}
    m = re.search(r"of (\d+(?:\.\d+)?)\s*(gm|g)\b", t)
    if m:
        return {"g": float(m.group(1))}
    return {}


@dataclass
class Brand:
    id: int
    name: str
    price: float | None
    discontinued: bool
    manufacturer: str
    pack_label: str
    pairs: list  # [(salt, strength)]
    complete: bool  # False when the dataset lists only the first two ingredients
    form: str
    pack: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return make_key(self.pairs)

    @property
    def salts(self) -> list:
        return sorted({s for s, _ in self.pairs})

    def unit_price(self, kind: str):
        """Price per tablet/capsule ('unit') or per ml ('ml'), if the pack size allows it."""
        if not self.price:
            return None
        if kind == "unit" and self.pack.get("count"):
            return self.price / self.pack["count"]
        if kind == "ml" and self.pack.get("ml"):
            return self.price / self.pack["ml"]
        if kind == "g" and self.pack.get("g"):
            return self.price / self.pack["g"]
        return None


def load_brands(path: Path = RAW / "indian_medicine_brands.csv.gz") -> list[Brand]:
    out = []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            full = (r.get("salt_composition") or "").strip()
            c1 = (r.get("short_composition1") or "").strip()
            c2 = (r.get("short_composition2") or "").strip()
            if full:
                parts = [p for p in full.split(" + ") if p.strip()]
                complete = True
            else:
                parts = [p for p in (c1, c2) if p]
                complete = not c2  # single listed ingredient = complete; two listed = maybe more
            pairs = [p for p in (parse_component(x) for x in parts) if p]
            # same salt listed twice -> keep one
            seen, uniq = set(), []
            for s, st in pairs:
                if s not in seen:
                    seen.add(s)
                    uniq.append((s, st))
            if not uniq:
                continue
            try:
                price = float(r["price"]) if r["price"] not in ("", None) else None
            except ValueError:
                price = None
            out.append(Brand(
                id=int(r["id"]),
                name=r["name"].strip(),
                price=price,
                discontinued=str(r["Is_discontinued"]).strip().upper() == "TRUE",
                manufacturer=re.sub(r"\s+", " ", r["manufacturer_name"] or "").strip(),
                pack_label=(r["pack_size_label"] or "").strip(),
                pairs=uniq,
                complete=complete,
                form=form_class(r["name"] + " " + (r["pack_size_label"] or "")),
                pack=parse_pack(r["pack_size_label"]),
            ))
    return out


# ---------------------------------------------------------------- bans

BAN_FORM_WORDS = re.compile(
    r"\b(oral liquid|oral suspension|suspension|syrup|tablets?|capsules?|injection|infusion|cream|ointment|gel|lotion|"
    r"drops?|eye drops|ear drops|powder|granules|sachets?|dry syrup|expectorant|linctus|liquid|soap|shampoo|kit|"
    r"dispersible|sustained release|sr|er|mr|kid|paediatric|pediatric|for oral use|oral)\b",
    re.I,
)


@dataclass
class Ban:
    id: str
    text: str
    list: str
    notification: str
    date: str
    status: str
    pairs: list  # [(salt, strength or '')]
    form: str | None

    @property
    def in_force(self) -> bool:
        return self.status.strip().lower() == "banned"

    @property
    def salts(self) -> list:
        return sorted({s for s, _ in self.pairs})

    @property
    def has_strengths(self) -> bool:
        return bool(self.pairs) and all(st for _, st in self.pairs)


def parse_ban_text(text: str):
    t = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    form = form_class(t) if BAN_FORM_WORDS.search(t) else None
    pairs = []
    for part in re.split(r"\s*\+\s*", t):
        if not part.strip():
            continue
        st = strength_tokens(part)
        s = re.sub(r"\(.*?\)", " ", part)
        s = re.sub(r"\d+(?:\.\d+)?\s*(mg|mcg|g|gm|iu|%|ml|lakh iu|million iu)\b(\s*(per|/)\s*\d*\s*(ml|g|gm))?", " ", s, flags=re.I)
        s = re.sub(r"\b(w/w|w/v|v/v|each|per)\b", " ", s, flags=re.I)
        s = BAN_FORM_WORDS.sub(" ", s)
        salt = clean_salt(s)
        if salt and not re.fullmatch(r"[\d. ]*", salt):
            pairs.append((salt, st[0] if len(st) == 1 else ""))
    seen, uniq = set(), []
    for s, st in pairs:
        if s not in seen:
            seen.add(s)
            uniq.append((s, st))
    return uniq, form


def load_bans(path: Path = RAW / "cdsco_banned_fdcs.csv") -> list[Ban]:
    out = []
    with open(path, encoding="utf-8") as f:
        for i, r in enumerate(csv.DictReader(f)):
            pairs, form = parse_ban_text(r["combination"])
            n_parts = len([x for x in re.split(r"\s*\+\s*", r["combination"]) if x.strip()])
            if len(pairs) < 2 or len(pairs) != n_parts:
                continue  # need 2+ ingredients we can name, each named once (skip garbled rows)
            out.append(Ban(
                id=f"ban-{i + 1}",
                text=re.sub(r"\s+", " ", r["combination"]).strip(),
                list=r["list"].strip(),
                notification=re.sub(r"\s+", " ", r["notification"]).strip(),
                date=r["date"].strip(),
                status=r["status"].strip(),
                pairs=pairs,
                form=form,
            ))
    return out


def ban_matches(brand: Brand, ban: Ban) -> str | None:
    """'exact' when the brand's full composition is the banned combination,
    'likely' when the dataset lists only two ingredients and those two are the banned pair,
    None otherwise."""
    if brand.salts != ban.salts:
        return None
    if ban.has_strengths:
        bs = dict(brand.pairs)
        if any(bs.get(s) != st for s, st in ban.pairs):
            return None
    allowed = ban_allowed_forms(ban.text)
    if allowed is not None and brand.form not in allowed:
        return None
    if re.search(r"\bdispersible\b", ban.text, re.I) and not re.search(r"\b(dt|dispersible)\b", brand.name, re.I):
        return None
    # In Indian brand names "MR" usually means "with a muscle relaxant", not modified release,
    # so a ban on a sustained-release combination needs SR/ER/CR/XR in the brand name itself.
    if re.search(r"\b(sr|er|sustained release|extended release)\b", ban.text, re.I) and not re.search(r"\b(sr|er|cr|xr)\b", brand.name, re.I):
        return None
    return "exact" if brand.complete else "likely"


def ban_allowed_forms(text: str):
    """Dosage forms a ban entry covers, from the words in its text (None = any form)."""
    t = text.lower()
    allowed = set()
    if re.search(r"\b(sr|er|sustained release|extended release)\b", t):
        allowed |= {"tab_mr", "cap_mr"}
    elif re.search(r"\btablets?\b", t):
        allowed |= {"tab", "tab_mr"}
    if re.search(r"\bcapsules?\b", t):
        allowed |= {"cap", "cap_mr"}
    if re.search(r"\b(oral liquid|suspension|syrup|dry syrup|drops|expectorant|linctus|liquid|elixir)\b", t):
        allowed |= {"liquid", "drops"}
    if re.search(r"\b(injection|infusion)\b", t):
        allowed |= {"inj"}
    if re.search(r"\b(cream|ointment|gel|lotion|soap|shampoo)\b", t):
        allowed |= {"topical"}
    return allowed or None


# ---------------------------------------------------------------- Jan Aushadhi generics

FORM_WORDS = r"(tablets?|capsules?|oral suspension|suspension|syrup|injection|oral solution|solution|cream|ointment|gel|drops?|lotion|powder|granules|suppositor(?:y|ies)|inhaler|spray|elixir|sachets?)"


def parse_pmbjp_name(name: str):
    n = re.sub(r"\s+", " ", name.replace("\xa0", " "))
    low = n.lower()
    strengths = strength_tokens(low)
    s = re.sub(r"\(([^)]*)\)", lambda m: " " if re.search(r"release|resistant|coated|aspirin|equivalent|as ", m.group(1)) else m.group(0), low)
    s = re.sub(r"\d+(?:\.\d+)?\s*(mg|mcg|g|gm|iu|%|ml)\b(\s*(per|/)\s*\d*\s*(ml|g|gm))?", " ", s)
    s = re.sub(r"\b(ip|bp|usp|i\.p\.)\b", " ", s)
    s = re.sub(r"\b(prolonged|sustained|extended|modified|controlled|delayed)[- ]release\b", " ", s)
    s = re.sub(r"\b(gastro[- ]resistant|enteric[- ]coated|film[- ]coated|dispersible|chewable|orally disintegrating|mouth dissolving|uncoated|paediatric|pediatric|oral|in flavour base|flavoured|sugar free|per|w/w|w/v)\b", " ", s)
    s = re.sub(r"\b" + FORM_WORDS + r"\b.*$", " ", s)
    salts = [clean_salt(p) for p in re.split(r",|\band\b|\+|\bwith\b", s) if p.strip()]
    salts = [x for x in salts if x and not re.fullmatch(r"[\d. ]*", x)]
    if salts and len(salts) == len(strengths):
        return list(zip(salts, strengths))
    if len(salts) == 1 and len(strengths) == 1:
        return [(salts[0], strengths[0])]
    return None


def parse_unit_size(unit_size: str) -> dict:
    t = (unit_size or "").lower()
    m = re.search(r"(\d+)\s*'?\s*s\b", t) or re.search(r"(\d+)\s*(?:tablets|tabs|capsules|caps)\b", t)
    if m:
        return {"count": int(m.group(1))}
    m = re.search(r"(\d+(?:\.\d+)?)\s*ml", t)
    if m:
        return {"ml": float(m.group(1))}
    m = re.search(r"(\d+(?:\.\d+)?)\s*(g|gm)\b", t)
    if m:
        return {"g": float(m.group(1))}
    return {}


@dataclass
class Generic:
    code: int
    name: str
    pairs: list
    form: str
    unit_size: str
    pack: dict
    mrp: float
    group: str

    @property
    def key(self) -> str:
        return make_key(self.pairs)

    def unit_price(self, kind: str):
        if kind == "unit" and self.pack.get("count"):
            return self.mrp / self.pack["count"]
        if kind == "ml" and self.pack.get("ml"):
            return self.mrp / self.pack["ml"]
        if kind == "g" and self.pack.get("g"):
            return self.mrp / self.pack["g"]
        return None


def load_generics(path: Path = RAW / "pmbjp_products.json") -> tuple[list[Generic], dict]:
    d = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for r in d["rows"]:
        if not r.get("mrp") or r.get("status") != 1:
            continue
        pairs = parse_pmbjp_name(r["genericName"])
        if not pairs:
            continue
        out.append(Generic(
            code=int(r["drugCode"]),
            name=re.sub(r"\s+", " ", r["genericName"]).strip(),
            pairs=pairs,
            form=form_class(r["genericName"]),
            unit_size=r.get("unitSize") or "",
            pack=parse_unit_size(r.get("unitSize") or ""),
            mrp=float(r["mrp"]),
            group=r.get("groupName") or "",
        ))
    meta = {"source": d.get("source"), "fetched_at": d.get("fetched_at"), "reported_total": d.get("reported_total")}
    return out, meta


# ---------------------------------------------------------------- NPPA ceiling prices

NPPA_SOURCES = [
    {"file": "nppa_nlem2022_767_wpi_2026.pdf", "list": "NLEM 2022",
     "url": "https://nppa.gov.in/storage/uploads/tender/0fd8be342c35d5a46a13b281cadc5e4f.pdf"},
    {"file": "nppa_nlem2015_138_wpi_2026.pdf", "list": "NLEM 2015",
     "url": "https://nppa.gov.in/storage/uploads/tender/0d883ca9b600c8a13cec452376176fc4.pdf"},
]


def _unit_kind(u: str) -> str:
    t = u.lower().strip()
    if t.startswith("each pack") or "pack" in t:
        return "pack"
    if re.search(r"\bml\b", t):
        return "ml"
    if re.search(r"\b(gm|g|gram)\b", t):
        return "g"
    if re.search(r"tablet|capsule|suppository|pessary|lozenge", t):
        return "unit"
    return "pack"


@dataclass
class Ceiling:
    id: str
    list: str
    medicine: str
    dosage: str
    unit_text: str
    unit_kind: str
    form: str
    pairs: list
    ceiling: float
    so: str | None

    @property
    def key(self) -> str:
        return make_key(self.pairs)


def load_ceilings() -> list[Ceiling]:
    import pdfplumber

    out = []
    for src in NPPA_SOURCES:
        pdf = pdfplumber.open(RAW / src["file"])
        text0 = "\n".join((p.extract_text() or "") for p in pdf.pages)
        so = re.search(r"S\.O\.\s*(\d+)\s*\(E\)\.?\s*[—-]", text0)
        so_number = f"S.O. {so.group(1)}(E)" if so else None
        for page in pdf.pages:
            for tb in page.extract_tables():
                for r in tb:
                    if not r or len(r) < 5:
                        continue
                    cells = [(c or "").replace("\n", " ").strip() for c in r]
                    if not cells[0].isdigit() or not all(ord(ch) < 128 for ch in cells[1] + cells[2]):
                        continue
                    med, dose, unit, price = cells[1], cells[2], cells[3], cells[4]
                    try:
                        ceiling = float(price.replace(",", ""))
                    except ValueError:
                        continue
                    salts = [clean_salt(p) for p in re.split(r"\s*\+\s*|\s+and\s+", med) if p.strip()]
                    strengths = strength_tokens(dose)
                    if len(salts) == len(strengths):
                        pairs = list(zip(salts, strengths))
                    elif len(salts) == 1 and strengths:
                        pairs = [(salts[0], strengths[0])]
                    else:
                        continue
                    out.append(Ceiling(
                        id=f"{'22' if '2022' in src['list'] else '15'}-{cells[0]}",
                        list=src["list"], medicine=re.sub(r"\s+", " ", med), dosage=re.sub(r"\s+", " ", dose),
                        unit_text=unit, unit_kind=_unit_kind(unit), form=form_class(dose + " " + unit),
                        pairs=pairs, ceiling=ceiling, so=so_number,
                    ))
    return out
