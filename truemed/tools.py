"""The tools an AI agent may call. Shared by the Gemini agent (agent.py) and the MCP server (mcp_server.py).

Each tool returns plain JSON-able data from the graph, including the graph path behind each answer,
so the agent can cite where every claim came from.
"""
from __future__ import annotations

import re

from . import queries as Q


def search_brands(name: str) -> list[dict]:
    """Find medicine brands sold in India by (part of) their name. Returns id, name, composition, maker, price, pack."""
    return [{k: r[k] for k in ("id", "name", "composition", "maker", "price", "pack", "discontinued")}
            for r in Q.search(name, limit=8)]


def check_medicine(brand_id: int) -> dict:
    """Run TrueMed's four checks on one brand id: CDSCO banned combination, Jan Aushadhi generic,
    NPPA ceiling price, and other brands with the same composition. Includes graph paths as evidence."""
    r = Q.check(int(brand_id))
    if "error" in r:
        return r
    return {
        "brand": r["brand"],
        "verdict": r["verdict"],
        "banned_combinations": r["bans"],
        "jan_aushadhi_generic": r["generic"],
        "ceiling_price": r["cap"],
        "same_composition_examples": r["same_medicine"],
        "same_composition_count": r["same_medicine_count"],
        "disclaimer": r["disclaimer"],
    }


def check_prescription(brand_ids: list[int]) -> dict:
    """Check several brands taken together for an ingredient that appears in more than one of them."""
    return Q.prescription([int(x) for x in brand_ids])


def ban_list_for_ingredient(ingredient: str) -> list[dict]:
    """List CDSCO banned combinations that include an ingredient (e.g. 'nimesulide'),
    with how many brands in the dataset match each."""
    from .medlib import clean_salt
    return Q.q("""MATCH (x:BannedCombo)-[:INCLUDES]->(:Salt {name: $s})
                  OPTIONAL MATCH (b:Brand)-[:MATCHES_BAN]->(x)
                  RETURN x.text AS combination, x.notification AS notification, x.list AS list, x.status AS status,
                         count(DISTINCT b) AS matching_brands
                  ORDER BY matching_brands DESC LIMIT 25""", s=clean_salt(ingredient))


READ_ONLY = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|CALL\s+dbms|FOREACH)\b", re.I)


def run_cypher(query: str) -> list[dict]:
    """Run a read-only Cypher query on the TrueMed graph (max 50 rows).
    Labels: Brand, Salt, Manufacturer, BannedCombo, Generic, CeilingPrice, Source.
    Relationships: CONTAINS, MADE_BY, INCLUDES, FOR_SALT, MATCHES_BAN, HAS_GENERIC, CAPPED_BY."""
    if READ_ONLY.search(query):
        return [{"error": "Only read queries are allowed."}]
    return Q.run_readonly(query, limit=50)


TOOLS = [search_brands, check_medicine, check_prescription, ban_list_for_ingredient, run_cypher]
BY_NAME = {f.__name__: f for f in TOOLS}
