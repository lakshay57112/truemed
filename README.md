# TrueMed

**Type a medicine brand, get four answers: is it a banned combination, is there a cheaper Jan Aushadhi generic, is it within the government price cap, and which brands sell the same thing. Every answer shows the graph path it came from.**

Built for the Relate by Neo4j Hackathon ("Context, Connected").

![TrueMed checking a brand](docs/screenshot.png)

## Use case

In India the information you need to judge a medicine is split across four government and public lists that never talk to each other:

- **CDSCO** bans fixed-dose combinations (FDCs) under Section 26A of the Drugs and Cosmetics Act. 156 were banned in August 2024 alone. But a ban names ingredients, not brands, so nobody can look at a strip of tablets and know.
- **Jan Aushadhi** (PMBJP) sells generics with the same ingredients for much less, listed by generic name and drug code.
- **NPPA** fixes ceiling prices for essential medicines, listed by formulation.
- Brands are listed by name, with their composition.

The one thing all four share is the **ingredient**. Put that in the middle of a graph and the lists connect:

```
(:Brand 'Salvadol P Syrup')-[:CONTAINS]->(:Salt aceclofenac 50mg, :Salt paracetamol 125mg)
    <-[:INCLUDES]-(:BannedCombo 'Aceclofenac 50mg + Paracetamol 125mg oral liquid' S.O.3408 (E))
```

What the graph finds across the whole dataset:

- **4,527 brands** match **113 combinations** that CDSCO has banned (775 of them from the August 2024 list). 207 of these are full-composition matches; the rest match on the first two ingredients, which is all the dataset lists for many brands (see Limits).
- For the **126,624 brands** with an exact Jan Aushadhi equivalent, the generic is a **median 70.5% cheaper** per tablet or per ml.
- Taking two cold or fever medicines together is a common way to double-dose paracetamol without knowing it. The prescription check finds an ingredient that appears in more than one medicine.

Who it is for: patients and families checking what they were sold, chemists, and doctors who want a quick second look.

## How it uses Relate

- **Mode: directory** (`store/truemed/`, a WAL plus a Parquet checkpoint)
- **Why this mode:** the graph has 267k nodes and 822k relationships. As a single `.rl` file it was 115 MB, over GitHub's 100 MB file limit. The directory store holds the same graph in 27 MB, opens in about 3 seconds, and the app opens it **read-only**, so nothing you do in the app changes it.
- **What the graph models:**

| Node | From | Count |
|---|---|---|
| `:Brand` | Indian Medicine Dataset | 253,973 |
| `:Salt` (ingredient) | all four sources, one normalised name | 2,271 |
| `:Manufacturer` | Indian Medicine Dataset | 7,648 |
| `:BannedCombo` | CDSCO FDC ban lists (2021 consolidated, 2023, 2024, 2026) | 605 |
| `:Generic` | Jan Aushadhi product and MRP list | 1,715 |
| `:CeilingPrice` | NPPA S.O. 1575(E), in force from 1 April 2026 | 840 |

| Relationship | Meaning |
|---|---|
| `(:Brand)-[:CONTAINS {strength}]->(:Salt)` | composition |
| `(:BannedCombo)-[:INCLUDES {strength}]->(:Salt)` | what a ban covers |
| `(:Generic)-[:CONTAINS {strength}]->(:Salt)` | Jan Aushadhi composition |
| `(:CeilingPrice)-[:FOR_SALT {strength}]->(:Salt)` | what a price cap covers |
| `(:Brand)-[:MATCHES_BAN {match}]->(:BannedCombo)` | worked out: same set of ingredients, plus strengths and dosage form where the ban names them |
| `(:Brand)-[:HAS_GENERIC {saving_pct}]->(:Generic)` | worked out: same ingredients, strengths and form, with price per unit for both |
| `(:Brand)-[:CAPPED_BY {unit_price, ceiling}]->(:CeilingPrice)` | worked out: same formulation |
| `(:Brand)-[:MADE_BY]->(:Manufacturer)` | who markets it |

Relate features used:

- **Embedded Python** (`relate-db`): the build, the app, the CLI and the agent all run the graph in-process. No server.
- **Full-text indexes** (`CREATE FULLTEXT INDEX` + `db.index.fulltext.queryNodes`) for brand search.
- **Multi-hop Cypher** for every check, e.g. brand to ingredients to ban (`queries.py`).
- **`relate.viz`** (the neo4j-viz bridge) draws each brand's neighbourhood in the app.
- **Read-only opening** for the app, the CLI and the MCP server.
- An **MCP server** so any AI host can use the graph (see below).

## Setup and run

Needs Python 3.10+.

```bash
git clone https://github.com/lakshay57112/truemed
cd truemed
pip install -r requirements.txt
streamlit run app.py
```

The graph is already built and committed, so the app works straight away. No API key is needed for the four checks, the prescription check or the graph explorer.

Command line:

```bash
python -m truemed check "Salvadol P"
python -m truemed rx "Dolo 650 Tablet" "Sinarest New Tablet"
python -m truemed stats
python -m truemed cypher "MATCH (x:BannedCombo {in_force: true})<-[:MATCHES_BAN]-(b:Brand) RETURN x.text, count(b) AS brands ORDER BY brands DESC LIMIT 5"
```

Rebuild the graph from the raw files in `data/raw/` (about 75 seconds):

```bash
python -m truemed build
```

Tests:

```bash
python -m pytest -q
```

### The AI agent (optional, needs your own Gemini key)

The "Ask TrueMed" tab and `python -m truemed ask "..."` use **Google Gemini** (model `gemini-flash-latest` by default; set `GEMINI_MODEL` to change it). The agent can only answer by calling TrueMed's graph tools, and it quotes the notification number, drug code or S.O. number for each claim.

Give it your key in one of two ways:

- set the environment variable `GEMINI_API_KEY` before starting, or
- paste the key into the box on the "Ask TrueMed" tab (it is not stored).

```bash
export GEMINI_API_KEY=your-key        # Windows PowerShell: $env:GEMINI_API_KEY="your-key"
python -m truemed ask "Is Salvadol P syrup banned? Is there a cheaper option?"
```

### MCP server

Any MCP host (Claude Desktop, Gemini CLI, Cursor, ...) can use the same tools:

```json
{
  "mcpServers": {
    "truemed": { "command": "python", "args": ["-m", "truemed", "mcp"], "cwd": "/path/to/truemed" }
  }
}
```

Tools: `search_brands`, `check_medicine`, `check_prescription`, `ban_list_for_ingredient`, `run_cypher` (read-only).

## Does the graph help? The evaluation

`eval/questions.json` has 30 questions (16 on bans, 8 on Jan Aushadhi drug codes, 6 on NPPA ceiling prices). The answers come from the official lists, not from TrueMed. Each ban question gives the composition, so a model does not need to know the brand.

```bash
python eval/run_eval.py graph     # no AI, no key
python eval/run_eval.py all       # adds Gemini alone and Gemini + TrueMed (needs GEMINI_API_KEY)
```

| Mode | Correct | Bans | Generics | Ceiling prices |
|---|---|---|---|---|
| TrueMed graph, no AI | 30/30 | 16/16 | 8/8 | 6/6 |

Full results: `eval/results/`.

## Where the data lives

- **The graph:** `store/truemed/` (Relate directory store: `manifest.json`, `nodes/*.parquet`, `relationships/*.parquet`, `wal/`)
- **Raw sources:** `data/raw/` (the brand CSV, the CDSCO ban list, the Jan Aushadhi list, the two NPPA PDFs)
- **Code:** `truemed/sources.py` reads and cleans the sources, `truemed/link.py` works out the matches, `truemed/graph.py` writes the graph, `truemed/queries.py` asks it questions, `app.py` is the app

## Limits (please read)

- **"likely" vs "exact" ban matches.** For most brands the dataset lists only the first two ingredients. If those two are a banned pair, TrueMed says "likely" and asks you to check the pack, because a third ingredient would make it a different combination.
- **Only bans in force count.** Entries the consolidated list marks as stayed, revoked or quashed by a court are shown with their status but never called banned.
- **The brand list is a snapshot.** A brand may have been withdrawn since. A match means "this composition is banned", not "this is on shelves today".
- **Brand prices may be old** and some pack sizes are wrong. TrueMed allows 12% GST (the highest rate that has applied to medicines) before saying a price is above the cap, and asks you to check the MRP on the pack.
- **Not medical advice.** Do not stop or switch a medicine without asking your doctor or pharmacist.

## Data sources and licences

Code: MIT (`LICENSE`). Data keeps its sources' licences; the brand data is CC BY-SA 4.0. Details and credits, including the normalisation code reused from bill-lens (MIT): `NOTICE.md`.

Built with Relate (`relate-db`), neo4j-viz, Streamlit, pdfplumber, the MCP Python SDK and, for the optional agent, Google Gemini.
