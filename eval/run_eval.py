"""Does the graph help? 30 questions, answers taken from the official sources.

    python eval/run_eval.py graph            # TrueMed's graph alone, no AI, no key needed
    python eval/run_eval.py plain            # Gemini on its own (needs GEMINI_API_KEY)
    python eval/run_eval.py agent            # Gemini + TrueMed graph tools (needs GEMINI_API_KEY)
    python eval/run_eval.py all              # all three, then a comparison table

Results go to eval/results/<mode>.json and eval/results/summary.md.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

QUESTIONS = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))["questions"]
OUT = ROOT / "eval" / "results"

SUFFIX = {
    "ban": 'End your answer with one line of JSON: {"banned": true or false, "notification": "S.O. number or null"}',
    "generic": 'End your answer with one line of JSON: {"drug_code": number or null, "mrp": number or null}',
    "cap": 'End your answer with one line of JSON: {"ceiling_rupees": number or null}',
}


def norm_so(s) -> str:
    return re.sub(r"[^0-9]", "", str(s or "").split("(")[0]) if s else ""


def last_json(text: str) -> dict:
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", text or ""))):
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
    return {}


def score(q: dict, got: dict) -> dict:
    e = q["expected"]
    if q["kind"] == "ban":
        ok = got.get("banned") is e["banned"]
        so_ok = (not e["banned"]) or (ok and norm_so(got.get("notification")) == norm_so(e["notification"]))
        return {"correct": ok, "evidence_correct": ok and so_ok}
    if q["kind"] == "generic":
        try:
            ok = int(got.get("drug_code")) == e["drug_code"]
        except (TypeError, ValueError):
            ok = False
        return {"correct": ok, "evidence_correct": ok}
    try:
        ok = abs(float(got.get("ceiling_rupees")) - e["ceiling_rupees"]) <= 0.02 * e["ceiling_rupees"]
    except (TypeError, ValueError):
        ok = False
    return {"correct": ok, "evidence_correct": ok}


def answer_graph(q: dict) -> dict:
    """No AI at all: resolve the brand and read the answer off the graph."""
    from truemed import queries as Q
    hit = Q.resolve(q["brand"])
    if not hit:
        return {"text": "brand not found", "json": {}}
    r = Q.check(hit["id"])
    if q["kind"] == "ban":
        active = [x for x in r["bans"] if x["in_force"]]
        j = {"banned": bool(active), "notification": active[0]["notification"] if active else None}
        text = r["verdict"]["ban"] + (" Path: " + active[0]["path"] if active else "")
    elif q["kind"] == "generic":
        g = r["generic"][0] if r["generic"] else {}
        j = {"drug_code": g.get("code"), "mrp": g.get("mrp")}
        text = r["verdict"]["generic"]
    else:
        c = r["cap"][0] if r["cap"] else {}
        j = {"ceiling_rupees": c.get("ceiling")}
        text = r["verdict"]["cap"]
    return {"text": text, "json": j}


def answer_llm(q: dict, mode: str) -> dict:
    from truemed.agent import ask, ask_plain
    prompt = q["question"] + "\n\n" + SUFFIX[q["kind"]]
    out = ask(prompt) if mode == "agent" else ask_plain(prompt)
    return {"text": out["answer"], "json": last_json(out["answer"]), "trace": out.get("trace")}


def run(mode: str) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for q in QUESTIONS:
        t = time.time()
        try:
            a = answer_graph(q) if mode == "graph" else answer_llm(q, mode)
        except Exception as e:  # count failures as wrong, keep going
            a = {"text": f"ERROR: {e}", "json": {}}
        s = score(q, a["json"])
        rows.append({"id": q["id"], "kind": q["kind"], "brand": q["brand"], "expected": q["expected"],
                     "got": a["json"], **s, "seconds": round(time.time() - t, 2), "answer": a["text"][:1500]})
        print(f"{mode:6} {q['id']:7} {'✓' if s['correct'] else '✗'} {q['brand']}")
        if mode != "graph":
            time.sleep(1)  # stay inside free-tier rate limits
    summary = {"mode": mode, "n": len(rows), "correct": sum(r["correct"] for r in rows),
               "evidence_correct": sum(r["evidence_correct"] for r in rows),
               "by_kind": {k: f"{sum(r['correct'] for r in rows if r['kind'] == k)}/{sum(1 for r in rows if r['kind'] == k)}"
                           for k in ("ban", "generic", "cap")}}
    (OUT / f"{mode}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1, ensure_ascii=False),
                                      encoding="utf-8")
    print(json.dumps(summary))
    return summary


def write_summary():
    lines = ["| Mode | Correct | With the right evidence | Bans | Generics | Ceiling prices |", "|---|---|---|---|---|---|"]
    names = {"plain": "Gemini alone", "agent": "Gemini + TrueMed graph", "graph": "TrueMed graph, no AI"}
    for mode in ("plain", "agent", "graph"):
        f = OUT / f"{mode}.json"
        if not f.exists():
            continue
        s = json.loads(f.read_text(encoding="utf-8"))["summary"]
        b = s["by_kind"]
        lines.append(f"| {names[mode]} | {s['correct']}/{s['n']} | {s['evidence_correct']}/{s['n']} | "
                     f"{b['ban']} | {b['generic']} | {b['cap']} |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "graph"
    for m in (["graph", "plain", "agent"] if mode == "all" else [mode]):
        run(m)
    write_summary()
