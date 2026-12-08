"""Work out the computed relationships between the four sources.

These become relationships in the graph:
  (:Brand)-[:MATCHES_BAN {match}]->(:BannedCombo)
  (:Brand)-[:HAS_GENERIC {brand_unit_price, generic_unit_price, saving_pct}]->(:Generic)
  (:Brand)-[:CAPPED_BY {unit_price, ceiling, limit_with_gst, over_pct}]->(:CeilingPrice)
"""
from __future__ import annotations

from collections import defaultdict

from .sources import Ban, Brand, Ceiling, Generic, ban_matches, form_group

# Ceiling prices exclude GST. To avoid false alarms we allow the highest GST rate
# that has applied to medicines (12%) before calling a listed price "above the cap".
GST_ALLOWANCE = 0.12


def link_bans(brands: list[Brand], bans: list[Ban]):
    by_salts = defaultdict(list)
    for ban in bans:
        by_salts[tuple(ban.salts)].append(ban)
    out = []
    for b in brands:
        if len(b.pairs) < 2:
            continue
        for ban in by_salts.get(tuple(b.salts), []):
            m = ban_matches(b, ban)
            if m:
                out.append((b.id, ban.id, m))
    return out


def _price_kind(form: str) -> str:
    return "ml" if form_group(form) == "oral_liquid" else "unit"


def link_generics(brands: list[Brand], generics: list[Generic]):
    idx = defaultdict(list)
    for g in generics:
        idx[(g.key, form_group(g.form))].append(g)
    out = []
    for b in brands:
        cands = idx.get((b.key, form_group(b.form)))
        if not cands:
            continue
        kind = _price_kind(b.form)
        bu = b.unit_price(kind)
        best = None
        same_form = [g for g in cands if g.form == b.form]
        for g in (same_form or cands):
            gu = g.unit_price(kind)
            if gu is None:
                continue
            if best is None or gu < best[1]:
                best = (g, gu)
        if best is None:
            # same medicine, but pack sizes do not allow a per-unit comparison
            out.append((b.id, cands[0].code, None, None, None))
            continue
        g, gu = best
        saving = round(100 * (1 - gu / bu), 1) if bu else None
        out.append((b.id, g.code, round(bu, 4) if bu else None, round(gu, 4), saving))
    return out


def link_ceilings(brands: list[Brand], ceilings: list[Ceiling]):
    idx = defaultdict(list)
    for c in ceilings:
        if c.unit_kind in ("unit", "ml"):
            idx[(c.key, form_group(c.form))].append(c)
    out = []
    for b in brands:
        cands = idx.get((b.key, form_group(b.form)))
        if not cands:
            continue
        c = next((x for x in cands if x.form == b.form), cands[0])  # same exact form first (tablet vs capsule)
        up = b.unit_price(c.unit_kind)
        if up is None:
            out.append((b.id, c.id, None, c.ceiling, None, None))
            continue
        limit = c.ceiling * (1 + GST_ALLOWANCE)
        over = round(100 * (up / limit - 1), 1) if up > limit else 0.0
        out.append((b.id, c.id, round(up, 4), c.ceiling, round(limit, 4), over))
    return out
