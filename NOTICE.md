# Data and code from others

## Data (`data/raw/`, and the graph built from it in `store/truemed/`)

| File | Source | Licence / status |
|---|---|---|
| `indian_medicine_brands.csv.gz` | [Indian Medicine Dataset](https://github.com/junioralive/Indian-Medicine-Dataset) by JuniorAlive (`DATA/updated_indian_medicine_data.csv`, cut down to 9 columns), a copy of the [A-Z Medicine Dataset of India](https://www.kaggle.com/datasets/shudhanshusingh/az-medicine-dataset-of-india) by Shudhanshu Singh | MIT (Copyright (c) 2024 JuniorAlive) for the GitHub copy; the Kaggle original is CC BY-SA 4.0, so the brand data in this repo and in the graph is shared under CC BY-SA 4.0 too |
| `cdsco_banned_fdcs.csv` | Fixed-dose combinations prohibited under Section 26A of the Drugs and Cosmetics Act, 1940: CDSCO lists at https://cdsco.gov.in/opencms/opencms/en/Drugs/FDC/ (16 FDCs, 11.06.2026; 156 FDCs, 02.08.2024; 14 FDCs, 02.06.2023; consolidated list as on 22.11.2021). Machine-readable extraction from [utsav-s-r/Medicine-Interaction-Analysis](https://github.com/utsav-s-r/Medicine-Interaction-Analysis) (`data/cdsco/banned_fdcs.csv`) | Government of India notifications |
| `pmbjp_products.json` | Jan Aushadhi "Product & MRP List", https://janaushadhi.gov.in/product-portfolio/product-mrp-list (fetched 16 Nov 2026), as saved by [satanrayshe/bill-lens](https://github.com/satanrayshe/bill-lens) | Government of India price list |
| `nppa_nlem2022_767_wpi_2026.pdf`, `nppa_nlem2015_138_wpi_2026.pdf` | NPPA notifications revising ceiling prices of scheduled formulations (S.O. 1575(E), 25 March 2026, in force from 1 April 2026), https://nppa.gov.in/en/view_more?id=4 | Government of India notifications |

## Code

- `truemed/medlib.py` is vendored from [bill-lens](https://github.com/satanrayshe/bill-lens) (`scripts/medlib.py`), MIT License, Copyright (c) 2026 satanrayshe. TrueMed adds the synonyms at the bottom of the file and two small changes in `clean_salt` (one spelling for sulphate/sulfate, trailing slashes removed).
- The NPPA table reader and the Jan Aushadhi name parser in `truemed/sources.py` are adapted from bill-lens `scripts/build_data.py` (same licence).

MIT License text for bill-lens:

```
Copyright (c) 2026 satanrayshe

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

None of these sources promises that its data is complete or current. TrueMed is an information tool, not medical advice.
