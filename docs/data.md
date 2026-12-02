# Data: what was messy and how it was cleaned

Profile of the full CFPB file (snapshot 2026-12-01): **19,556,230 complaints, 15 columns, 2011-12-01 to 2026-11-30**. Every count below is from that profile. Each cleaning rule lives in exactly one dbt file, named in the last column.

## Pipeline

```mermaid
flowchart LR
    DL["download.py<br/>zip → complaints.csv<br/>resumable, snapshot-pinned"] --> LD["load.py<br/>random 1M-row sample<br/>raw_complaints (all text)"]
    LD --> STG["stg_complaints<br/>names, types, blanks,<br/>state, ZIP, tags"]
    STG --> INT["int_complaints_mapped<br/>old names → current<br/>(seeds)"]
    INT --> F["fct_complaints"]
    INT --> D["dim_company · dim_product<br/>dim_issue · dim_location"]
    F & D --> SL["semantic_layer.yml<br/>descriptions, values,<br/>15 metrics, glossary"]
```

`uv run python -m pipeline` runs all of it, then checks the semantic layer against the database.

## Sampling

The CSV is ordered newest-first, so its first 10,000 rows all fall between 2024-01-05 and 2026-07-20, which hides the 2017 and 2023 renames. `load.py` takes a **deterministic random sample** instead: the 1,000,000 rows with the smallest `hash(Complaint ID, seed)`. The same CSV, row count and seed always give the same rows, on any machine. `data/sample.csv` (500 rows, used by CI) is drawn the same way and spans 2012–2026.

Counts in answers are counts **in the sample**. The answer composer says so in every answer's assumptions.

## Cleaning rules

| # | Problem found | Rule | Where |
|---|---|---|---|
| R1 | Complaint ID is text | cast to BIGINT (0 duplicates) | `stg_complaints` |
| R2 | Dates are text | `try_cast` to DATE; a malformed date becomes NULL instead of failing the build | `stg_complaints` |
| R3 | Stray spaces and empty strings | trim; `''` → NULL | `stg_complaints` |
| R4 | 24 company names with extra spaces | trim and collapse whitespace | `stg_complaints` |
| R5 | 1,653 rows spell out `UNITED STATES MINOR OUTLYING ISLANDS` | → `UM`; 64k missing states stay NULL | `stg_complaints` |
| R6 | ZIPs: 93.5% 5-digit, 5.8% masked `021XX`, 139k `XXXXX`, a few hundred malformed (`2011-`) | `zip_code` = real 5-digit ZIPs only; `zip3` = known 3-digit prefix | `stg_complaints` |
| R7 | `Timely response?` is `Yes`/`No` text | → boolean | `stg_complaints` |
| R8 | `Tags` is a comma list, NULL for 96% | → `is_servicemember`, `is_older_american` booleans | `stg_complaints` |
| R9 | `Company public response` NULL for 45% (no statement; the field didn't exist before 2015) | kept as NULL, documented | `stg_complaints` |
| R10 | 7,050 complaints "sent" before they were received | `days_to_company` NULL for those, never negative | `stg_complaints` |
| R11 | Products renamed on 2017-04-24 and 2023-08-25 (21 raw names → 11 current) | `product_map` seed (product level) + `sub_product_map` seed (sub-product moved or renamed; takes precedence) | `int_complaints_mapped` |
| R12 | Issues renamed (180 raw names) | `issue_map` seed for the 53 renames with a clear one-to-one equivalent; others kept | `int_complaints_mapped` |
| R13 | One wide table | star schema: `fct_complaints` + `dim_company`, `dim_product`, `dim_issue`, `dim_location` | `models/marts/` |

After R11, every one of the 11 current products has complaints in all three eras (before 2017, 2017–22, 2023+).

## Choices that change answers

These are judgment calls. Each one is visible in a seed or model, so a different choice is a one-line change.

- **Pre-2017 `Credit card` complaints have no sub-product.** They stay NULL and aren't guessed.
- **`Credit card or prepaid card` (2017–2023)** splits by sub-product: prepaid sub-products → `Prepaid card`, everything else → `Credit card`.
- **`Consumer Loan` (pre-2017)**: vehicle loan/lease → `Vehicle loan or lease`; installment loans, lines of credit, title and pawn loans → `Payday loan, title loan, personal loan, or advance loan`.
- **`Credit repair services`** moved from the credit-reporting product to `Debt or credit management` (the 2023 taxonomy).
- **Old company responses** (`Closed with relief`, `Closed without relief`, `Closed`, before 2017) are kept as they are. The relief metrics count `Closed with relief` as relief.
- **Issues without a clear modern equivalent** (e.g. `Rewards`, `Credit decision / Underwriting`) keep their old names. After mapping, 0.3% of complaints use an issue name retired before August 2023.
- **Sub-issues are not mapped.**

## How it's checked

`dbt build` runs 55 data tests on every build. They cover: keys unique and not null; every foreign key resolves; every category column holds only its documented values (the `allowed_values` test, the same list the LLM is shown); every product maps to one of the 11 current names; no complaint is dropped or duplicated (raw rows = fact rows); and no duplicate mapping rows. Then `pipeline/semantic_layer.py` checks that every documented table and column exists, every database column is documented, and all 15 metrics run.
