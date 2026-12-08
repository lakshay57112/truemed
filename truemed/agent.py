"""A Gemini agent that answers medicine questions only from the TrueMed graph.

    python -m truemed ask "Is Salvadol P syrup banned?"        (needs GEMINI_API_KEY)

The model is chosen with GEMINI_MODEL (default: gemini-flash-latest).
"""
from __future__ import annotations

import json
import os

from .tools import BY_NAME, TOOLS

SYSTEM = """You are TrueMed, an assistant for people in India checking their medicines.
Answer ONLY from the TrueMed tools. Always call search_brands first to find the brand id, then check_medicine.
For every claim about a ban, a generic or a price, quote the evidence: the CDSCO notification number,
the Jan Aushadhi drug code, or the NPPA S.O. number, which the tools return.
If the tools do not cover something, say so; never guess compositions, bans or prices.
When a ban match is 'likely', say the dataset lists only two ingredients so the pack should be checked.
Never give dosing advice. End with: "Check with your doctor or pharmacist before changing any medicine."
Keep answers short and plain."""

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")


def _client(api_key: str | None):
    from google import genai
    return genai.Client(api_key=api_key or os.environ.get("GEMINI_API_KEY"))


def ask(question: str, api_key: str | None = None, model: str = DEFAULT_MODEL, max_steps: int = 8) -> dict:
    """Agent mode: Gemini with the TrueMed graph tools."""
    from google.genai import types

    client = _client(api_key)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        tools=TOOLS,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0,
    )
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]
    trace = []
    for _ in range(max_steps):
        resp = client.models.generate_content(model=model, contents=contents, config=config)
        calls = resp.function_calls or []
        if not calls:
            return {"answer": resp.text or "", "trace": trace, "model": model}
        contents.append(resp.candidates[0].content)
        parts = []
        for fc in calls:
            fn = BY_NAME.get(fc.name)
            args = dict(fc.args or {})
            try:
                result = fn(**args) if fn else {"error": f"unknown tool {fc.name}"}
            except Exception as e:  # report tool errors back to the model
                result = {"error": str(e)}
            trace.append({"tool": fc.name, "args": args, "result": result})
            parts.append(types.Part.from_function_response(name=fc.name, response={"result": result}))
        contents.append(types.Content(role="user", parts=parts))
    return {"answer": "Stopped after too many steps.", "trace": trace, "model": model}


def ask_plain(question: str, api_key: str | None = None, model: str = DEFAULT_MODEL) -> dict:
    """Baseline mode for the evaluation: the same model, no tools, no graph."""
    from google.genai import types

    client = _client(api_key)
    resp = client.models.generate_content(
        model=model, contents=question,
        config=types.GenerateContentConfig(temperature=0, system_instruction=(
            "You are a knowledgeable assistant on medicines sold in India. Answer briefly.")))
    return {"answer": resp.text or "", "model": model}


if __name__ == "__main__":
    import sys
    out = ask(" ".join(sys.argv[1:]) or "Is Salvadol P syrup banned?")
    print(out["answer"])
    print(json.dumps(out["trace"], indent=1, ensure_ascii=False)[:4000])
