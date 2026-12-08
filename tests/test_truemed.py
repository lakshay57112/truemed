"""Run with:  python -m pytest -q"""
import json
import subprocess
import sys
from pathlib import Path

from truemed.medlib import clean_salt, strength_tokens
from truemed.sources import Ban, Brand, ban_matches, parse_ban_text

ROOT = Path(__file__).resolve().parent.parent


def brand(name, pairs, form="tab", complete=True):
    return Brand(id=1, name=name, price=10.0, discontinued=False, manufacturer="X", pack_label="strip of 10 tablets",
                 pairs=pairs, complete=complete, form=form)


def ban(text):
    pairs, form = parse_ban_text(text)
    return Ban(id="b", text=text, list="l", notification="S.O.1(E)", date="2024-08-12", status="banned",
               pairs=pairs, form=form)


def test_salt_names_are_normalised():
    assert clean_salt("Amoxycillin") == "amoxicillin"
    assert clean_salt("Chlorpheniramine Maleate") == "chlorpheniramine"
    assert clean_salt("Lignocaine HCl") == "lidocaine"
    assert clean_salt("Zinc Sulphate") == "zinc sulfate"
    assert clean_salt("Potassium Chloride") == "potassium chloride"  # the salt word is the drug here


def test_strengths():
    assert strength_tokens("250 mg/5 mL") == ["50mg/ml"]
    assert strength_tokens("50mcg") == ["0.05mg"]


def test_ban_with_strengths_needs_the_same_strengths():
    b = ban("Aceclofenac 50mg + Paracetamol 125mg oral liquid")
    assert ban_matches(brand("Syrup", [("aceclofenac", "50mg"), ("paracetamol", "125mg")], form="liquid"), b) == "exact"
    assert ban_matches(brand("Tab", [("aceclofenac", "100mg"), ("paracetamol", "325mg")]), b) is None


def test_ban_respects_dosage_form():
    b = ban("Ofloxacin + Ornidazole Suspension")
    assert ban_matches(brand("Susp", [("ofloxacin", "50mg"), ("ornidazole", "125mg")], form="liquid"), b)
    assert ban_matches(brand("Tab", [("ofloxacin", "200mg"), ("ornidazole", "500mg")]), b) is None


def test_dispersible_and_sustained_release_bans():
    d = ban("Nimesulide + Paracetamol dispersible tablets")
    assert ban_matches(brand("Nimu-P Tablet", [("nimesulide", ""), ("paracetamol", "")]), d) is None
    assert ban_matches(brand("Nimu-P DT Tablet", [("nimesulide", ""), ("paracetamol", "")]), d)
    sr = ban("Aceclofenac (SR) + Paracetamol")
    # "MR" in Indian brand names usually means "with a muscle relaxant", not modified release
    assert ban_matches(brand("Acec-MR Tablet", [("aceclofenac", ""), ("paracetamol", "")], form="tab_mr"), sr) is None
    assert ban_matches(brand("Acec SR Tablet", [("aceclofenac", ""), ("paracetamol", "")], form="tab_mr"), sr)


def test_two_listed_ingredients_is_only_likely():
    b = ban("Nimesulide + Serratiopeptidase")
    assert ban_matches(brand("T", [("nimesulide", "100mg"), ("serratiopeptidase", "15mg")], complete=False), b) == "likely"


def test_store_is_committed():
    assert (ROOT / "store" / "truemed" / "manifest.json").exists()


def test_graph_answers_the_eval_set():
    out = subprocess.run([sys.executable, str(ROOT / "eval" / "run_eval.py"), "graph"], capture_output=True, text=True,
                         cwd=ROOT, timeout=600)
    assert out.returncode == 0, out.stderr
    summary = json.loads((ROOT / "eval" / "results" / "graph.json").read_text(encoding="utf-8"))["summary"]
    assert summary["correct"] == summary["n"]
