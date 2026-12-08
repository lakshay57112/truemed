"""The questions TrueMed asks the graph. Every answer carries the graph path it came from."""
from __future__ import annotations

import atexit
import re
import queue
import threading
from concurrent.futures import Future
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "store" / "truemed"

DISCLAIMER = ("TrueMed is an information tool built from public datasets, some of them out of date. "
              "It is not medical advice. Do not stop or switch a medicine without asking your doctor or pharmacist.")


# Relate connections are thread-affine, while Streamlit and MCP call us from many threads.
# So one worker thread owns the connection and every query runs there.
_JOBS: queue.Queue = queue.Queue()
_CONN = {}


def _worker():
    while True:
        fn, fut = _JOBS.get()
        try:
            if "db" not in _CONN:
                _CONN["db"] = relate.connect(str(STORE), read_only=True)
            fut.set_result(fn(_CONN["db"]))
        except BaseException as e:  # hand the error to the caller
            fut.set_exception(e)


threading.Thread(target=_worker, name="relate-db", daemon=True).start()


def on_db(fn, *args, **kwargs):
    """Run fn(connection, ...) on the thread that owns the connection."""
    fut = Future()
    _JOBS.put((lambda c: fn(c, *args, **kwargs), fut))
    return fut.result()


def db():
    """Open the store (on the worker thread); used to warm up."""
    return on_db(lambda c: True)


def _close():
    if "db" in _CONN:
        fut = Future()
        _JOBS.put((lambda c: _CONN.pop("db").close(), fut))
        fut.result(timeout=10)


# Close on the worker thread before the interpreter starts tearing down modules.
getattr(threading, "_register_atexit", atexit.register)(_close)


def q(cypher: str, **params):
    return on_db(lambda c: list(c.execute(cypher, params)))


def _lucene(text: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text)
    return " AND ".join(f"{w.lower()}*" for w in words) if words else ""


def search(text: str, limit: int = 10) -> list[dict]:
    """Find brands by (part of) their name."""
    query = _lucene(text)
    if not query:
        return []
    rows = q("""CALL db.index.fulltext.queryNodes('brand_names', $query) YIELD node, score
                WITH node AS b, score MATCH (b)-[:MADE_BY]->(m:Manufacturer)
                RETURN b.id AS id, b.name AS name, b.composition AS composition, b.price AS price, b.pack AS pack,
                       b.discontinued AS discontinued, m.name AS maker, score
                ORDER BY score DESC, b.discontinued ASC, size(b.name) ASC LIMIT $limit""", query=query, limit=limit)
    return rows


def resolve(name_or_id) -> dict | None:
    """A brand id, an exact brand name, or the best search hit."""
    if isinstance(name_or_id, int) or (isinstance(name_or_id, str) and name_or_id.isdigit()):
        r = q("MATCH (b:Brand {id: $id}) RETURN b.id AS id, b.name AS name", id=int(name_or_id))
        return r[0] if r else None
    r = q("MATCH (b:Brand) WHERE b.name_lc = $n RETURN b.id AS id, b.name AS name ORDER BY b.discontinued LIMIT 1",
          n=str(name_or_id).strip().lower())
    if r:
        return r[0]
    hits = search(str(name_or_id), limit=1)
    return {"id": hits[0]["id"], "name": hits[0]["name"]} if hits else None


def check(brand_id: int) -> dict:
    """The four checks for one brand: banned combination, cheaper generic, price cap, same-medicine brands."""
    head = q("""MATCH (b:Brand {id: $id})-[:MADE_BY]->(m:Manufacturer)
                RETURN b.id AS id, b.name AS name, b.price AS price, b.pack AS pack, b.form AS form,
                       b.discontinued AS discontinued, b.complete AS complete, b.composition AS composition,
                       m.name AS maker""", id=brand_id)
    if not head:
        return {"error": f"No brand with id {brand_id}"}
    b = head[0]
    b["salts"] = q("""MATCH (:Brand {id: $id})-[c:CONTAINS]->(s:Salt)
                      RETURN s.name AS salt, c.strength AS strength ORDER BY s.name""", id=brand_id)

    bans = q("""MATCH (b:Brand {id: $id})-[mb:MATCHES_BAN]->(x:BannedCombo)-[i:INCLUDES]->(s:Salt)
                WITH x, mb, collect(s.name + CASE WHEN i.strength <> '' THEN ' ' + i.strength ELSE '' END) AS parts
                RETURN x.id AS id, x.text AS text, x.list AS list, x.notification AS notification, x.date AS date,
                       x.status AS status, x.in_force AS in_force, mb.match AS match, parts
                ORDER BY x.in_force DESC, x.date DESC""", id=brand_id)
    for x in bans:
        x["path"] = (f"(:Brand '{b['name']}')-[:CONTAINS]->({', '.join(f':Salt {s}' for s in x['parts'])})"
                     f"<-[:INCLUDES]-(:BannedCombo '{x['text']}' {x['notification']})")

    generic = q("""MATCH (b:Brand {id: $id})-[h:HAS_GENERIC]->(g:Generic)
                   RETURN g.code AS code, g.name AS name, g.mrp AS mrp, g.unit_size AS unit_size,
                          h.brand_unit_price AS brand_unit_price, h.generic_unit_price AS generic_unit_price,
                          h.saving_pct AS saving_pct""", id=brand_id)
    for g in generic:
        g["path"] = (f"(:Brand '{b['name']}')-[:CONTAINS]->(:Salt ...)<-[:CONTAINS]-"
                     f"(:Generic 'Jan Aushadhi code {g['code']}: {g['name']}')")

    cap = q("""MATCH (b:Brand {id: $id})-[c:CAPPED_BY]->(p:CeilingPrice)
               RETURN p.id AS id, p.medicine AS medicine, p.dosage AS dosage, p.unit AS unit, p.so AS so,
                      p.list AS list, c.ceiling AS ceiling, c.limit_with_gst AS limit_with_gst,
                      c.unit_price AS unit_price, c.over_pct AS over_pct""", id=brand_id)
    for c in cap:
        c["path"] = (f"(:Brand '{b['name']}')-[:CONTAINS]->(:Salt ...)<-[:FOR_SALT]-"
                     f"(:CeilingPrice '{c['medicine']} {c['dosage']}' {c['so']})")

    # Other brands with exactly the same ingredients, strengths, form and pack. Prices far below the
    # group's median are usually data errors, so the floor is a third of the median.
    same = q("""MATCH (b:Brand {id: $id})
                MATCH (o:Brand {composition: b.composition})
                WHERE o.id <> b.id AND o.form = b.form AND NOT o.discontinued AND o.price IS NOT NULL
                      AND o.pack = b.pack
                WITH percentileCont(o.price, 0.5) AS median, collect(o) AS others
                UNWIND others AS o
                WITH o, median WHERE o.price >= median / 3
                MATCH (o)-[:MADE_BY]->(m:Manufacturer)
                RETURN o.id AS id, o.name AS name, o.price AS price, m.name AS maker, median
                ORDER BY o.price ASC LIMIT 5""", id=brand_id)
    n_same = q("""MATCH (b:Brand {id: $id}) MATCH (o:Brand {composition: b.composition})
                  WHERE o.id <> b.id AND NOT o.discontinued RETURN count(o) AS n""", id=brand_id)[0]["n"]

    return {"brand": b, "bans": bans, "generic": generic, "cap": cap, "same_medicine": same,
            "same_medicine_count": n_same, "verdict": verdict(b, bans, generic, cap), "disclaimer": DISCLAIMER}


def verdict(b, bans, generic, cap) -> dict:
    active = [x for x in bans if x["in_force"]]
    out = {}
    if active:
        how = ("its full composition" if active[0]["match"] == "exact"
               else "the ingredients the dataset lists (it shows at most two, so check the pack)")
        out["ban"] = (f"Matches a combination banned by CDSCO ({active[0]['notification']}, {active[0]['list']}) "
                      f"on {how}.")
    elif bans:
        out["ban"] = f"Matches a combination whose ban is not in force: {bans[0]['status']}."
    else:
        out["ban"] = "No match with any CDSCO banned combination."
    if generic and generic[0]["saving_pct"] is not None:
        g = generic[0]
        out["generic"] = (f"Jan Aushadhi has the same medicine: {g['name']} at ₹{g['mrp']} for {g['unit_size']}"
                          + (f", about {g['saving_pct']:.0f}% cheaper per unit." if g["saving_pct"] > 0 else "."))
    elif generic:
        out["generic"] = f"Jan Aushadhi has the same medicine: {generic[0]['name']} at ₹{generic[0]['mrp']}."
    else:
        out["generic"] = "No exact Jan Aushadhi match (same ingredients, strengths and form)."
    if cap:
        c = cap[0]
        if c["unit_price"] is None:
            out["cap"] = f"Government ceiling price: ₹{c['ceiling']} per {c['unit']} ({c['so']})."
        elif c["over_pct"]:
            out["cap"] = (f"Listed price works out to ₹{c['unit_price']:.2f} per {c['unit']}, above the ceiling of "
                          f"₹{c['ceiling']} plus GST (at most ₹{c['limit_with_gst']:.2f}) set in {c['so']}. The dataset "
                          f"price may be old or the pack size wrong: check the MRP on the pack.")
        else:
            out["cap"] = (f"Listed price ₹{c['unit_price']:.2f} per {c['unit']} is within the ceiling of "
                          f"₹{c['ceiling']} plus GST (at most ₹{c['limit_with_gst']:.2f}) set in {c['so']}.")
    else:
        out["cap"] = "Not a price-controlled formulation (no NPPA ceiling for this exact medicine)."
    return out


def prescription(brand_ids: list[int]) -> dict:
    """Several medicines taken together: which ingredient appears in more than one of them?"""
    dup = q("""MATCH (b:Brand)-[c:CONTAINS]->(s:Salt) WHERE b.id IN $ids
               WITH s, collect(DISTINCT b.name + CASE WHEN c.strength <> '' THEN ' (' + c.strength + ')' ELSE '' END) AS brands
               WHERE size(brands) > 1
               RETURN s.name AS salt, brands ORDER BY size(brands) DESC""", ids=brand_ids)
    names = q("MATCH (b:Brand) WHERE b.id IN $ids RETURN b.id AS id, b.name AS name", ids=brand_ids)
    return {"brands": names, "duplicates": dup,
            "note": ("Taking two medicines with the same ingredient can mean a double dose. "
                     "Ask your doctor or pharmacist.") if dup else "No ingredient appears in more than one medicine."}


def headline() -> dict:
    """The numbers for the README and the demo, straight from the graph."""
    total = q("""MATCH (b:Brand)-[m:MATCHES_BAN]->(x:BannedCombo {in_force: true})
                 RETURN count(DISTINCT b) AS brands, count(DISTINCT x) AS combos,
                        count(DISTINCT CASE WHEN m.match = 'exact' THEN b END) AS exact,
                        count(DISTINCT CASE WHEN NOT b.discontinued THEN b END) AS not_discontinued""")[0]
    by_list = q("""MATCH (b:Brand)-[:MATCHES_BAN]->(x:BannedCombo {in_force: true})
                   RETURN x.list AS list, count(DISTINCT b) AS brands ORDER BY brands DESC""")
    top = q("""MATCH (b:Brand)-[:MATCHES_BAN]->(x:BannedCombo {in_force: true})
               RETURN x.text AS combination, x.notification AS notification, count(DISTINCT b) AS brands
               ORDER BY brands DESC LIMIT 10""")
    gen = q("""MATCH (b:Brand)-[h:HAS_GENERIC]->(:Generic) WHERE NOT b.discontinued AND h.saving_pct IS NOT NULL
               RETURN count(b) AS brands, percentileCont(h.saving_pct, 0.5) AS median_saving,
                      count(CASE WHEN h.saving_pct >= 50 THEN 1 END) AS half_or_more""")[0]
    graph = q("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC")
    rels = q("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC")
    return {"bans": total, "bans_by_list": by_list, "top_banned_combos": top, "generics": gen,
            "nodes": graph, "relationships": rels}


def neighbourhood(brand_id: int) -> dict:
    """Nodes and edges around one brand, for drawing."""
    rows = q("""MATCH (b:Brand {id: $id})
                OPTIONAL MATCH (b)-[:MADE_BY]->(m:Manufacturer)
                OPTIONAL MATCH (b)-[c:CONTAINS]->(s:Salt)
                OPTIONAL MATCH (b)-[:MATCHES_BAN]->(x:BannedCombo)
                OPTIONAL MATCH (b)-[:HAS_GENERIC]->(g:Generic)
                OPTIONAL MATCH (b)-[:CAPPED_BY]->(p:CeilingPrice)
                RETURN b.name AS brand, m.name AS maker, collect(DISTINCT [s.name, c.strength]) AS salts,
                       collect(DISTINCT [x.id, x.text, x.notification, x.in_force]) AS bans,
                       collect(DISTINCT [g.code, g.name]) AS generics,
                       collect(DISTINCT [p.id, p.medicine + ' ' + p.dosage, p.ceiling]) AS caps""", id=brand_id)
    return rows[0] if rows else {}


GRAPH_PATHS = """
    MATCH p = (:Brand {id: $id})-[:CONTAINS|MADE_BY|MATCHES_BAN|HAS_GENERIC|CAPPED_BY]->() RETURN p
    UNION MATCH p = (:Brand {id: $id})-[:MATCHES_BAN]->(:BannedCombo)-[:INCLUDES]->(:Salt) RETURN p
    UNION MATCH p = (:Brand {id: $id})-[:HAS_GENERIC]->(:Generic)-[:CONTAINS]->(:Salt) RETURN p
    UNION MATCH p = (:Brand {id: $id})-[:CAPPED_BY]->(:CeilingPrice)-[:FOR_SALT]->(:Salt) RETURN p"""


def viz_graph(brand_id: int):
    """The brand's neighbourhood (two hops through its salts) as a neo4j-viz VisualizationGraph."""
    from relate.viz import to_visualization_graph
    return on_db(lambda c: to_visualization_graph(c.execute(GRAPH_PATHS, {"id": brand_id})))


def run_readonly(cypher: str, limit: int = 200):
    """Run a judge's own Cypher against the read-only store."""
    def run(c):
        rows = []
        for i, r in enumerate(c.execute(cypher)):
            if i >= limit:
                break
            rows.append(r)
        return rows
    return on_db(run)
