"""Build the TrueMed graph in a single-file Relate store.

    (:Brand)-[:CONTAINS {strength}]->(:Salt)
    (:Brand)-[:MADE_BY]->(:Manufacturer)
    (:BannedCombo)-[:INCLUDES {strength}]->(:Salt)
    (:Generic)-[:CONTAINS {strength}]->(:Salt)
    (:CeilingPrice)-[:FOR_SALT {strength}]->(:Salt)
    (:Brand)-[:MATCHES_BAN {match}]->(:BannedCombo)
    (:Brand)-[:HAS_GENERIC {brand_unit_price, generic_unit_price, saving_pct}]->(:Generic)
    (:Brand)-[:CAPPED_BY {unit_price, ceiling, limit_with_gst, over_pct}]->(:CeilingPrice)
    (:Source) nodes record where each dataset came from.
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import relate

from . import link, sources

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "truemed"  # a directory store: WAL + Parquet checkpoint
BATCH = 5000


def _batches(rows, n=BATCH):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def _run(db, cypher, rows, label):
    t = time.time()
    for chunk in _batches(rows):
        db.execute(cypher, {"rows": chunk})
    print(f"  {label}: {len(rows):,} in {time.time() - t:.1f}s")


def build(store: Path = STORE, verbose: bool = True) -> dict:
    t0 = time.time()
    print("Loading sources ...")
    brands = sources.load_brands()
    bans = sources.load_bans()
    generics, pmbjp_meta = sources.load_generics()
    ceilings = sources.load_ceilings()
    print(f"  brands {len(brands):,} | bans {len(bans):,} | generics {len(generics):,} | ceilings {len(ceilings):,}")

    print("Linking ...")
    ban_links = link.link_bans(brands, bans)
    gen_links = link.link_generics(brands, generics)
    cap_links = link.link_ceilings(brands, ceilings)

    store.parent.mkdir(parents=True, exist_ok=True)
    if store.is_dir():
        shutil.rmtree(store)
    elif store.exists():
        store.unlink()
    db = relate.connect(str(store))

    print("Writing graph ...")
    for stmt in [
        "CREATE INDEX brand_id IF NOT EXISTS FOR (b:Brand) ON (b.id)",
        "CREATE INDEX salt_name IF NOT EXISTS FOR (s:Salt) ON (s.name)",
        "CREATE INDEX maker_name IF NOT EXISTS FOR (m:Manufacturer) ON (m.name)",
        "CREATE INDEX ban_id IF NOT EXISTS FOR (x:BannedCombo) ON (x.id)",
        "CREATE INDEX generic_code IF NOT EXISTS FOR (g:Generic) ON (g.code)",
        "CREATE INDEX ceiling_id IF NOT EXISTS FOR (c:CeilingPrice) ON (c.id)",
    ]:
        db.execute(stmt)

    salts = sorted({s for b in brands for s in b.salts} | {s for x in bans for s in x.salts}
                   | {s for g in generics for s, _ in g.pairs} | {s for c in ceilings for s, _ in c.pairs})
    _run(db, "UNWIND $rows AS r CREATE (:Salt {name: r})", salts, "Salt")

    makers = sorted({b.manufacturer for b in brands if b.manufacturer})
    _run(db, "UNWIND $rows AS r CREATE (:Manufacturer {name: r})", makers, "Manufacturer")

    brand_rows = [{
        "id": b.id, "name": b.name, "name_lc": b.name.lower(), "price": b.price, "pack": b.pack_label,
        "form": b.form, "discontinued": b.discontinued, "complete": b.complete, "composition": b.key,
        "n_salts": len(b.pairs), "maker": b.manufacturer,
    } for b in brands]
    _run(db, """UNWIND $rows AS r
        CREATE (b:Brand {id: r.id, name: r.name, name_lc: r.name_lc, price: r.price, pack: r.pack, form: r.form,
                         discontinued: r.discontinued, complete: r.complete, composition: r.composition,
                         n_salts: r.n_salts})
        WITH b, r MATCH (m:Manufacturer {name: r.maker}) CREATE (b)-[:MADE_BY]->(m)""", brand_rows, "Brand + MADE_BY")

    contains = [{"id": b.id, "salt": s, "strength": st} for b in brands for s, st in b.pairs]
    _run(db, """UNWIND $rows AS r
        MATCH (b:Brand {id: r.id}) MATCH (s:Salt {name: r.salt})
        CREATE (b)-[:CONTAINS {strength: r.strength}]->(s)""", contains, "Brand CONTAINS")

    ban_rows = [{"id": x.id, "text": x.text, "list": x.list, "notification": x.notification, "date": x.date,
                 "status": x.status, "in_force": x.in_force, "salts": x.salts,
                 "pairs": [{"salt": s, "strength": st} for s, st in x.pairs]} for x in bans]
    _run(db, """UNWIND $rows AS r
        CREATE (x:BannedCombo {id: r.id, text: r.text, list: r.list, notification: r.notification, date: r.date,
                               status: r.status, in_force: r.in_force, n_salts: size(r.salts)})
        WITH x, r UNWIND r.pairs AS p MATCH (s:Salt {name: p.salt})
        CREATE (x)-[:INCLUDES {strength: p.strength}]->(s)""", ban_rows, "BannedCombo + INCLUDES")

    gen_rows = [{"code": g.code, "name": g.name, "mrp": g.mrp, "unit_size": g.unit_size, "form": g.form,
                 "group": g.group, "composition": g.key,
                 "pairs": [{"salt": s, "strength": st} for s, st in g.pairs]} for g in generics]
    _run(db, """UNWIND $rows AS r
        CREATE (g:Generic {code: r.code, name: r.name, mrp: r.mrp, unit_size: r.unit_size, form: r.form,
                           group: r.group, composition: r.composition})
        WITH g, r UNWIND r.pairs AS p MATCH (s:Salt {name: p.salt})
        CREATE (g)-[:CONTAINS {strength: p.strength}]->(s)""", gen_rows, "Generic + CONTAINS")

    cap_rows = [{"id": c.id, "list": c.list, "medicine": c.medicine, "dosage": c.dosage, "unit": c.unit_text,
                 "unit_kind": c.unit_kind, "ceiling": c.ceiling, "so": c.so, "form": c.form, "composition": c.key,
                 "pairs": [{"salt": s, "strength": st} for s, st in c.pairs]} for c in ceilings]
    _run(db, """UNWIND $rows AS r
        CREATE (c:CeilingPrice {id: r.id, list: r.list, medicine: r.medicine, dosage: r.dosage, unit: r.unit,
                                unit_kind: r.unit_kind, ceiling: r.ceiling, so: r.so, form: r.form,
                                composition: r.composition})
        WITH c, r UNWIND r.pairs AS p MATCH (s:Salt {name: p.salt})
        CREATE (c)-[:FOR_SALT {strength: p.strength}]->(s)""", cap_rows, "CeilingPrice + FOR_SALT")

    _run(db, """UNWIND $rows AS r
        MATCH (b:Brand {id: r[0]}) MATCH (x:BannedCombo {id: r[1]})
        CREATE (b)-[:MATCHES_BAN {match: r[2]}]->(x)""", [list(x) for x in ban_links], "MATCHES_BAN")

    _run(db, """UNWIND $rows AS r
        MATCH (b:Brand {id: r[0]}) MATCH (g:Generic {code: r[1]})
        CREATE (b)-[:HAS_GENERIC {brand_unit_price: r[2], generic_unit_price: r[3], saving_pct: r[4]}]->(g)""",
         [list(x) for x in gen_links], "HAS_GENERIC")

    _run(db, """UNWIND $rows AS r
        MATCH (b:Brand {id: r[0]}) MATCH (c:CeilingPrice {id: r[1]})
        CREATE (b)-[:CAPPED_BY {unit_price: r[2], ceiling: r[3], limit_with_gst: r[4], over_pct: r[5]}]->(c)""",
         [list(x) for x in cap_links], "CAPPED_BY")

    src_rows = [
        {"name": "brands", "title": "Indian Medicine Dataset (A-Z Medicine Dataset of India)",
         "url": "https://github.com/junioralive/Indian-Medicine-Dataset", "licence": "MIT (repo); CC BY-SA 4.0 (Kaggle original)",
         "rows": len(brands)},
        {"name": "bans", "title": "CDSCO: FDCs prohibited under Section 26A of the Drugs and Cosmetics Act",
         "url": "https://cdsco.gov.in/opencms/opencms/en/Drugs/FDC/", "licence": "Government of India notifications",
         "rows": len(bans)},
        {"name": "generics", "title": "Jan Aushadhi (PMBJP) product and MRP list",
         "url": pmbjp_meta.get("source") or "https://janaushadhi.gov.in/product-portfolio/product-mrp-list",
         "licence": "Government of India price list", "rows": len(generics), "fetched_at": pmbjp_meta.get("fetched_at")},
        {"name": "ceilings", "title": "NPPA ceiling prices of scheduled formulations (NLEM 2022 and 2015, w.e.f. 1 Apr 2026)",
         "url": "https://nppa.gov.in/en/view_more?id=4", "licence": "Government of India notifications", "rows": len(ceilings)},
    ]
    db.execute("UNWIND $rows AS r CREATE (s:Source) SET s = r", {"rows": src_rows})

    db.execute("CREATE FULLTEXT INDEX brand_names IF NOT EXISTS FOR (b:Brand) ON EACH [b.name]")
    db.execute("CREATE FULLTEXT INDEX generic_names IF NOT EXISTS FOR (g:Generic) ON EACH [g.name]")
    db.execute("CREATE FULLTEXT INDEX salt_names IF NOT EXISTS FOR (s:Salt) ON EACH [s.name]")

    stats = {
        "brands": len(brands), "salts": len(salts), "manufacturers": len(makers), "bans": len(bans),
        "generics": len(generics), "ceilings": len(ceilings), "ban_links": len(ban_links),
        "generic_links": len(gen_links), "ceiling_links": len(cap_links), "seconds": round(time.time() - t0, 1),
    }
    print("Done:", stats)
    db.close()
    return stats


if __name__ == "__main__":
    build()
