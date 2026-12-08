### How TrueMed works

Four public datasets that never talk to each other are joined through one shared node type: the **ingredient** (`:Salt`).

| Dataset | Graph |
|---|---|
| 253,973 Indian medicine brands with composition and price | `(:Brand)-[:CONTAINS {strength}]->(:Salt)`, `(:Brand)-[:MADE_BY]->(:Manufacturer)` |
| CDSCO lists of fixed-dose combinations banned under Section 26A | `(:BannedCombo)-[:INCLUDES]->(:Salt)` |
| Jan Aushadhi (PMBJP) product and MRP list | `(:Generic)-[:CONTAINS]->(:Salt)` |
| NPPA ceiling prices (NLEM 2022 and 2015, from 1 April 2026) | `(:CeilingPrice)-[:FOR_SALT]->(:Salt)` |

From those shared ingredients TrueMed works out three relationships:

- `(:Brand)-[:MATCHES_BAN]->(:BannedCombo)` when a brand has exactly the banned set of ingredients (and the strengths and dosage form, where the ban names them)
- `(:Brand)-[:HAS_GENERIC]->(:Generic)` when Jan Aushadhi sells the same ingredients, strengths and form, with the price per tablet or per ml for both
- `(:Brand)-[:CAPPED_BY]->(:CeilingPrice)` when NPPA fixes a ceiling price for that exact formulation

Every answer shows the path it came from, for example:

```
(:Brand 'Salvadol P Syrup')-[:CONTAINS]->(:Salt aceclofenac 50mg, :Salt paracetamol 125mg)
    <-[:INCLUDES]-(:BannedCombo 'Aceclofenac 50mg + Paracetamol 125mg oral liquid' S.O.3408 (E))
```

### What the matches mean, and their limits

- **exact**: the dataset gives the brand's full composition and it is the banned combination.
- **likely**: the dataset lists only a brand's first two ingredients, and those two are a banned pair. The pack may show a third ingredient, which would make it a different combination. Check the pack.
- Only bans **in force** count. Entries the consolidated list marks as stayed, revoked or quashed are shown with their status but never called banned.
- The brand dataset is a community snapshot. A brand listed here may since have been withdrawn, so a match means "this composition is banned", not "this is on shelves today".
- Prices in the brand dataset may be old, and some pack sizes are wrong. TrueMed allows the highest GST rate (12%) before calling a listed price "above the cap", and asks you to check the MRP on the pack.
- TrueMed is an information tool, not medical advice. Do not stop or switch a medicine without asking your doctor or pharmacist.
