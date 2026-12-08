"""TrueMed command line.

    python -m truemed check "Dolo 650"          four checks for one medicine
    python -m truemed rx "Dolo 650" "Sinarest"  duplicate ingredients across medicines
    python -m truemed stats                     headline numbers from the graph
    python -m truemed cypher "MATCH ..."        run a read-only query
    python -m truemed ask "question"            Gemini agent over the graph (needs GEMINI_API_KEY)
    python -m truemed mcp                       serve the tools over MCP (stdio)
    python -m truemed build                     rebuild store/truemed from data/raw
"""
from __future__ import annotations

import json
import sys


def _print_check(name: str):
    from . import queries as Q
    hit = Q.resolve(name)
    if not hit:
        print(f"No brand found for {name!r}")
        return
    r = Q.check(hit["id"])
    b = r["brand"]
    print(f"\n{b['name']}  ·  {b['maker']}  ·  ₹{b['price']}  ·  {b['pack']}")
    print(f"composition: {b['composition']}" + ("" if b["complete"] else "  (dataset lists only two ingredients)"))
    for k, title in (("ban", "Banned combination"), ("generic", "Jan Aushadhi generic"), ("cap", "Price cap")):
        print(f"\n[{title}] {r['verdict'][k]}")
    paths = [x["path"] for x in r["bans"]] + [g["path"] for g in r["generic"]] + [c["path"] for c in r["cap"]]
    if paths:
        print("\nGraph paths:")
        for p in paths:
            print("  " + p)
    if r["same_medicine"] and any(x["in_force"] for x in r["bans"]):
        print(f"\n{r['same_medicine_count']:,} other brands list the same composition, so they match the same ban."
              " Ask your doctor for a different medicine, not a different brand.")
    elif r["same_medicine"]:
        print(f"\nSame composition and pack ({r['same_medicine_count']:,} brands share the composition):")
        for x in r["same_medicine"]:
            print(f"  ₹{x['price']:>8}  {x['name']}  ({x['maker']})")
    print("\n" + r["disclaimer"])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    if cmd == "check":
        _print_check(" ".join(rest))
    elif cmd == "rx":
        from . import queries as Q
        ids = [Q.resolve(x)["id"] for x in rest if Q.resolve(x)]
        print(json.dumps(Q.prescription(ids), indent=1, ensure_ascii=False))
    elif cmd == "stats":
        from . import queries as Q
        print(json.dumps(Q.headline(), indent=1, ensure_ascii=False))
    elif cmd == "cypher":
        from . import queries as Q
        for row in Q.run_readonly(" ".join(rest), limit=50):
            print(json.dumps(row, ensure_ascii=False, default=str))
    elif cmd == "ask":
        from .agent import ask
        out = ask(" ".join(rest))
        print(out["answer"])
    elif cmd == "mcp":
        from .mcp_server import main as serve
        serve()
    elif cmd == "build":
        from .graph import build
        build()
    else:
        print(f"Unknown command {cmd!r}\n{__doc__}")


if __name__ == "__main__":
    main()
