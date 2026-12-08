"""TrueMed: is this medicine banned, over the price cap, or available cheaper?

Run:  streamlit run app.py
"""
from __future__ import annotations

import os

import streamlit as st
import streamlit.components.v1 as components

from truemed import queries as Q

st.set_page_config(page_title="TrueMed", page_icon="💊", layout="wide")


@st.cache_resource(show_spinner="Opening the TrueMed graph ...")
def warm():
    Q.db()
    Q.search("paracetamol", limit=1)
    return True


@st.cache_data(show_spinner=False)
def headline():
    return Q.headline()


@st.cache_data(show_spinner=False)
def do_search(text: str):
    return Q.search(text, limit=12)


@st.cache_data(show_spinner=False)
def do_check(brand_id: int):
    return Q.check(brand_id)


COLOURS = {"Brand": "#4C8BF5", "Salt": "#F2B134", "BannedCombo": "#E5484D", "Generic": "#30A46C",
           "CeilingPrice": "#8E4EC6", "Manufacturer": "#8B8D98"}


def graph_html(brand_id: int) -> str | None:
    """Draw the brand's neighbourhood with Relate's built-in neo4j-viz bridge."""
    try:
        g = Q.viz_graph(brand_id)
    except ImportError:  # neo4j-viz not installed
        return None
    for n in g.nodes:
        props = n.properties or {}
        label = (props.get("labels") or ["?"])[0]
        cap = props.get("name") or props.get("text") or (f"{props.get('medicine', '')} {props.get('dosage', '')}")
        n.caption = str(cap)[:45]
        n.color = COLOURS.get(label, "#cccccc")
        n.size = 30 if label == "Brand" else 18
    for r in g.relationships:
        st_ = (r.properties or {}).get("strength") or ""
        r.caption = f"{r.caption} {st_}".strip()
    present = {(n.properties or {}).get("labels", ["?"])[0] for n in g.nodes}
    g.set_legend(nodes={k: v for k, v in COLOURS.items() if k in present})
    return g.render(height="520px", theme="light").data


warm()
h = headline()

st.title("💊 TrueMed")
st.markdown("**Is your medicine banned, over the government price cap, or available cheaper?** "
            "One search runs four checks across four public datasets joined in one Relate graph.")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Brands checked", f"{dict((n['label'], n['n']) for n in h['nodes'])['Brand']:,}")
c2.metric("Brands matching a CDSCO banned combination", f"{h['bans']['brands']:,}",
          help="Matched on the ingredients the dataset lists. See 'How it works'.")
c3.metric("Banned combinations found in the data", f"{h['bans']['combos']}")
c4.metric("Median saving with Jan Aushadhi", f"{h['generics']['median_saving']:.0f}%",
          help=f"Across {h['generics']['brands']:,} brands that have an exact Jan Aushadhi equivalent.")

tab_check, tab_rx, tab_ask, tab_explore, tab_about = st.tabs(
    ["🔍 Check a medicine", "🧾 Check a prescription", "🤖 Ask TrueMed", "🕸️ Explore the graph", "ℹ️ How it works"])

with tab_check:
    text = st.text_input("Medicine name", value="Salvadol P", placeholder="e.g. Dolo 650, Augmentin 625, Sinarest")
    hits = do_search(text) if text.strip() else []
    if not hits:
        st.info("Type a brand name to start.")
    else:
        options = {f"{x['name']} · {x['maker']} · ₹{x['price']} · {x['pack']}"
                   + (" · discontinued" if x["discontinued"] else ""): x["id"] for x in hits}
        choice = st.selectbox("Pick the exact product", list(options))
        res = do_check(options[choice])
        b, v = res["brand"], res["verdict"]
        st.subheader(b["name"])
        st.caption(f"{b['maker']} · ₹{b['price']} · {b['pack']} · composition: {b['composition']}"
                   + ("" if b["complete"] else " · the dataset lists only the first two ingredients"))
        active_ban = any(x["in_force"] for x in res["bans"])
        k1, k2, k3 = st.columns(3)
        with k1:
            (st.error if active_ban else st.success)("**Banned combination?**\n\n" + v["ban"])
        with k2:
            (st.success if res["generic"] else st.info)("**Cheaper Jan Aushadhi generic?**\n\n" + v["generic"])
        with k3:
            over = res["cap"] and res["cap"][0]["over_pct"]
            (st.warning if over else st.info)("**Within the government price cap?**\n\n" + v["cap"])

        if res["same_medicine"] and active_ban:
            st.markdown(f"**{res['same_medicine_count']:,} other brands in the data list the same composition**, "
                        "so they match the same banned combination. Ask your doctor for a different medicine, "
                        "not a different brand.")
        elif res["same_medicine"]:
            st.markdown(f"**Same ingredients, strength and pack from other brands** "
                        f"({res['same_medicine_count']:,} brands share this composition):")
        if res["same_medicine"] and not active_ban:
            st.dataframe([{"Brand": x["name"], "Maker": x["maker"], "Price ₹": x["price"]}
                          for x in res["same_medicine"]], hide_index=True, width="stretch")
            if not b["complete"]:
                st.caption("The dataset lists at most two ingredients, so check the other brand's pack too: a name "
                           "ending in LB, for example, usually means an added lactic acid bacillus.")

        with st.expander("Why? The graph paths behind these answers"):
            for x in res["bans"]:
                st.code(x["path"] + f"\nstatus: {x['status']} · match: {x['match']} · date: {x['date']}", language="cypher")
            for g in res["generic"]:
                st.code(g["path"], language="cypher")
            for c in res["cap"]:
                st.code(c["path"], language="cypher")
            if not (res["bans"] or res["generic"] or res["cap"]):
                st.write("No ban, generic or ceiling-price node is connected to this brand.")

        html = graph_html(b["id"])
        if html:
            st.markdown("**This brand in the graph**")
            if hasattr(st, "iframe"):
                st.iframe(html, height=540)
            else:
                components.html(html, height=540, scrolling=False)
        st.caption(res["disclaimer"])

with tab_rx:
    st.markdown("Add every medicine someone is taking. TrueMed finds ingredients that appear in more than one "
                "(a common cause of accidental double doses with cold and fever medicines).")
    picks = []
    cols = st.columns(3)
    defaults = ["Dolo 650 Tablet", "Sinarest New Tablet", "Allegra 120mg Tablet"]
    for i, col in enumerate(cols):
        t = col.text_input(f"Medicine {i + 1}", value=defaults[i], key=f"rx{i}")
        if t.strip():
            hs = do_search(t)
            if hs:
                picks.append(hs[0]["id"])
                col.caption(f"→ {hs[0]['name']}: {hs[0]['composition']}")
    if len(picks) >= 2:
        r = Q.prescription(picks)
        if r["duplicates"]:
            for d in r["duplicates"]:
                st.error(f"**{d['salt']}** is in: " + ", ".join(d["brands"]))
            st.warning(r["note"])
        else:
            st.success(r["note"])
        st.code("MATCH (b:Brand)-[:CONTAINS]->(s:Salt) WHERE b.id IN $ids\n"
                "WITH s, collect(b.name) AS brands WHERE size(brands) > 1 RETURN s.name, brands", language="cypher")

with tab_ask:
    st.markdown("Ask in plain words, e.g. *\"Is Salvadol P syrup banned, and what should I ask my chemist for "
                "instead?\"* The agent can only answer from the graph, and shows the path for every claim.")
    key = os.environ.get("GEMINI_API_KEY") or st.text_input("Gemini API key (not stored)", type="password")
    question = st.text_input("Your question", value="Is Salvadol P syrup banned? Is there a cheaper option?")
    if st.button("Ask", disabled=not key):
        from truemed.agent import ask
        with st.spinner("Checking the graph ..."):
            out = ask(question, api_key=key)
        st.markdown(out["answer"])
        with st.expander("Tool calls and graph paths"):
            st.json(out["trace"])

with tab_explore:
    st.markdown("**Banned combinations with the most matching brands in the dataset**")
    st.dataframe(h["top_banned_combos"], hide_index=True, width="stretch")
    a, bcol = st.columns(2)
    a.markdown("**Matches by ban list**")
    a.dataframe(h["bans_by_list"], hide_index=True, width="stretch")
    bcol.markdown("**What is in the graph**")
    bcol.dataframe(h["nodes"] + [{"label": f"-[:{r['type']}]->", "n": r["n"]} for r in h["relationships"]],
                   hide_index=True, width="stretch")
    st.markdown("**Run your own Cypher** (read-only)")
    cy = st.text_area("Cypher", height=120, value=(
        "MATCH (b:Brand)-[:MATCHES_BAN]->(x:BannedCombo {in_force: true})-[:INCLUDES]->(s:Salt {name: 'nimesulide'})\n"
        "RETURN x.text AS combination, x.notification AS notification, count(DISTINCT b) AS brands\n"
        "ORDER BY brands DESC LIMIT 10"))
    if st.button("Run"):
        try:
            st.dataframe(Q.run_readonly(cy), width="stretch")
        except Exception as e:  # show Relate's own error message
            st.error(str(e))

with tab_about:
    st.markdown(open("docs/how_it_works.md", encoding="utf-8").read())
