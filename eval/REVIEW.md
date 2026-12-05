# Benchmark v2: review list

> **For Mrunal and Mark, drafted by Claude on 2026-12-05.** Nothing here is final until you approve it. For now the frozen answers in [answers/](answers/) follow these drafts, so s0 to s3 can be re-tested as soon as you are happy. If you change a definition or a gold SQL, the answers are refrozen first (two commands, under [After the review](#after-the-review)).

## What changed

- **The first 100 questions:** 13 fixed. 5 answers changed, 7 questions were reworded so they have one reading, and one note was corrected ([section 3](#3-check-the-13-fixes-to-the-first-100)).
- **50 new questions, q101 to q150**, worded the way people ask. They use nicknames ("Chase"), relative time ("last year", "these days"), judgment words ("serious", "safest") and several questions in one. Each was written from what the data holds and checked against it, and each ranked answer was checked for a close runner-up ([section 4](#4-check-the-50-new-questions)).
  - 48 of them use a vague word, which has one written-down meaning in [definitions/terms.yaml](../definitions/terms.yaml).
  - 13 have several parts; such a question passes only when every part is answered.
- **Definitions in the database:** the pipeline loads the severity table into schema `definitions` with a fingerprint. A changed definition can't silently change the answers.
- **Scoring:** answers per part, the new outcome `missing_parts`, and NULL and NaN (0/0) both counting as "no value". The report shows accuracy for each question set, with and without the questions that need a definition.

In all: 150 questions and 164 frozen answers. On the 500-row sample many new questions have empty or zero answers; only the full data's answers matter for the research.

## 1. Decided: how the flagship question ranks companies (q137)

q137 is Mrunal's question: "What are the most serious complaints, which companies have them, and which companies are safe?". No product is named, so companies are ranked within the largest products of the last 3 years (`no_product_named`). The largest is credit reporting, with 13.1 million complaints, but the draft severity table rates only **3** of them high, all of them card complaints filed under credit reporting. As first drafted:
- its **most serious** companies were JPMorgan Chase, Capital One and TransUnion, each because of **one** stray complaint;
- its **safest** were decided by the lowest medium share, because the other 143 companies tie at 0%: Checkr, Credit Karma, FISERV.

**Mrunal chose option B on 2026-12-05:** a product is ranked only if at least 1% of its complaints are serious. Credit reporting drops out and money transfer (31% serious) comes in, next to debt collection (14.9%), credit cards (13.7%) and checking (13.3%). The cutoff itself decides nothing close: any cutoff from 0.01% to 13% picks the same four products. The new money transfer rows:
- **most serious**: Wells Fargo 64.1%, Chime 62.5%, Navy Federal 60.9% (4th: Truist, 56.8%);
- **safest**: Early Warning Services (Zelle) 11.5%, Winklevoss 14.4%, Robinhood 18.5% (4th: MoneyGram, 20.0%).

The options that were weighed, for the record:

| Option | What changes | q137 would then rank |
|---|---|---|
| A. Keep the draft | nothing | the credit reporting rows above |
| **B. Skip products with almost no serious complaints (chosen)** | `no_product_named` takes the 4 largest products in which at least 1% of complaints are serious | debt collection, credit cards, checking, and money transfer; credit reporting is left out |
| C. Rate some credit reporting problems high | in the severity table: "Information belongs to someone else" (4.9M in 3 years) and/or "Credit inquiries you don't recognize" (697k), as possible identity theft | credit reporting by real numbers, but "serious" then means mostly credit report disputes, and every other answer about serious complaints moves too |
| D. Ask instead of guessing | an architecture answers that credit reporting has too few serious complaints to rank | scoring this needs a different kind of answer; not before s8 (result checks) |

C is still open as a question about the severity table itself: [definitions/README.md](../definitions/README.md) lists it as point 1 of "Review these first". It would now matter only for a question about credit reporting by name.

## 2. Approve the definitions

- **The severity table**: the 11 points of "Review these first" in [definitions/README.md](../definitions/README.md). It decides which complaints are "serious", which 15 questions depend on.
- **The 18 terms in [terms.yaml](../definitions/terms.yaml).** Each gives one meaning, what it gives on today's data and the SQL that applies it. The ones marked `review:` are where you may want a different choice:
  - `last_3_years`: a question about serious complaints, or a ranking of companies by a share, that names no time uses the last 3 years. The alternative is all years.
  - `big_banks`: JPMorgan Chase, Bank of America, Wells Fargo and Citibank, the four largest by assets. Capital One gets more complaints than Citibank.
  - `serious`: it points back to the severity table. (`no_product_named` is decided: section 1.)
- **Other choices to check** (no `review:` mark, but still choices):
  - `still_open` doesn't count 'Untimely response'.
  - `money_back` doesn't count 2011-2012's 'Closed with relief'.
  - `most_serious_complaints` names the serious complaints people file most, because the tiers don't rank complaints within the high tier.
  - Every company ranking needs at least 500 complaints (`company_rate_minimum`).
  - Relative time counts back from the data's last day, 2026-11-09, not from today.

## 3. Check the 13 fixes to the first 100

Found by an independent review of the first 100 questions, each checked against the data before changing anything.

| Case | What changed | Why | Answer |
|---|---|---|---|
| q002 | gold SQL | A company spelled two ways now counts once: 12 names have a twin that differs only in case, spaces or punctuation ('SETERUS INC', 'Seterus, Inc.') | 8,211 → **8,199** |
| q069 | gold SQL | Complaints per company, with the twins counted once as in q002 | 2,317.42 → **2,320.81** |
| q070 | gold SQL | The 3 'Credit card or prepaid card' complaints with no sub-product are mobile wallet complaints (2021), so they aren't credit card complaints | 546,217 → **546,214** |
| q081 | gold SQL | The same 3 complaints go to money transfer in the crosswalk | credit card 546,217 → **546,214**; money transfer 203,019 → **203,022** |
| q083 | gold SQL | Same as q081 | 203,019 → **203,022** |
| q006 | question | "Not closed yet" also fit 'Untimely response'; now "still marked as in progress" | unchanged |
| q027 | question | "No public response at all" could also mean "chooses not to provide" (2.2 times as many); now "left completely blank" | unchanged |
| q031 | question | Now says the group with no response recorded is included | unchanged |
| q064, q066 | question | Now say to ignore complaints sent before they were received, which the gold SQL already excluded | unchanged |
| q074 | question | "Credit reporting" now excludes credit repair, as the gold SQL does: "credit reports or other consumer reports (not credit repair)" | unchanged |
| q076 | question | Says it counts mortgage complaints | unchanged |
| q079 | notes | The issue has four wordings, not three | unchanged |

## 4. Check the 50 new questions

How they were made:
- The data was explored first: what people complain about, about which companies, where and when.
- The questions were written the way a user would ask them.
- Each gold SQL follows [terms.yaml](../definitions/terms.yaml), and each answer was checked against the data.
- For every top-N answer the runner-up was checked. Where it was nearly tied, the question was changed:
  - q143 asks for the least timely bank, because two banks tie at 100% on time;
  - q144 asks about money transfer instead of mortgages, whose safest companies were 0.01 points apart;
  - q149 leaves out the credit bureaus, which are within 2% of each other.
- Every ranking breaks ties by name, so the answers are deterministic.

Close calls that remain, for you to judge:
- q129: Optum Bank has 501 checking complaints in the window, just over the minimum of 500.
- q135: third and fourth place are 24.3% and 23.7%.
- q115: the three companies all answered 0% of their complaints on time this year; the next is at 37%.
- q107: 2025 is the peak (5,535). 2026 had 4,329 by November 9, and stays below 2025 even at that pace for a whole year.
- q137 and q144: the 3rd and 4th safest money transfer companies are Robinhood at 18.5% and MoneyGram at 20.0%.

In the table, a question with several parts has a row per part, with the part spelled out in italics (the LLM sees only the question). Ranked answers are in rank order; for a table, rows are joined with ";" and columns with "·".

| Case | Question | Answer on the full data | Needs |
|---|---|---|---|
| q101 | How many complaints did Chase get last year? | 24,458 | last_year |
| q102 | How many complaints came in last month? | 754,226 | last_month |
| q103 | How many complaints have come in so far this year, and how many had come in by the same date last year? | 6,345,991 · 4,562,599 | this_year, same_period_last_year |
| q104 | What share of last year's complaints were about credit reports? | 88.38 | last_year |
| q105 | Which 5 companies had the biggest increase in complaints from 2024 to 2025? | EQUIFAX, INC.; TRANSUNION INTERMEDIATE HOLDINGS, INC.; Experian Information Solutions Inc.; Block, Inc.; CBC Companies, Inc. |  |
| q106 | Which company got the most complaints about crypto last year? | Block, Inc. | crypto, last_year |
| q107 | In which year did crypto complaints peak? | 2025 | crypto |
| q108 | What do people complain about most with Capital One these days? | Incorrect information on your report | recently |
| q109 | Which state filed the most complaints about debt collectors last year? | TX | last_year |
| q110 | How many servicemembers complained about their mortgage last year? | 4478 | last_year |
| q111 | For each of the big banks, what share of last year's complaints ended with money back? | BANK OF AMERICA, NATIONAL ASSOCIATION · 23.40; CITIBANK, N.A. · 17.78; JPMORGAN CHASE & CO. · 6.14; WELLS FARGO & COMPANY · 8.44 | big_banks, money_back, last_year |
| q112 | Over the last 3 years, which 3 credit card companies gave consumers money back most often? | Atlanticus Services Corporation; BANK OF AMERICA, NATIONAL ASSOCIATION; Bread Financial Holdings, Inc. | money_back, last_3_years, company_rate_minimum |
| q113 | How many complaints are still waiting for a company response? | 633,908 | still_open |
| q114 | How many complaints did older Americans file last year? | 37,472 | last_year |
| q115 | Which 3 companies most often failed to respond on time this year? | IPAC'S Inc.; Rent Recovery Solutions; Servicer under contract with Federal Student Aid | this_year, company_rate_minimum |
| q116 | Which 3 products had the highest share of complaints closed with money back last year? | Prepaid card; Credit card; Checking or savings account | money_back, last_year |
| q117 | How many complaints did each of the three credit bureaus get this year? | EQUIFAX, INC. · 1,738,227; Experian Information Solutions Inc. · 1,811,693; TRANSUNION INTERMEDIATE HOLDINGS, INC. · 2,068,966 | credit_bureaus, this_year |
| q118 | What were the 3 most common complaints about mortgages last year? | Trouble during payment process; Struggling to pay mortgage; Applying for a mortgage or refinancing an existing mortgage | last_year |
| q119 | How many student loan complaints were there each year from 2020 to 2025? | 2020 · 4385; 2021 · 4126; 2022 · 7952; 2023 · 10,633; 2024 · 14,657; 2025 · 21,281 |  |
| q120 | Which 5 companies got the most complaints from servicemembers last year? | EQUIFAX, INC.; TRANSUNION INTERMEDIATE HOLDINGS, INC.; Experian Information Solutions Inc.; NAVY FEDERAL CREDIT UNION; Block, Inc. | last_year |
| q121 | Which 3 states had the most complaints from older Americans last year? | CA; FL; TX | last_year |
| q122 | How many complaints last year took more than a week to reach the company? | 64,157 | last_year |
| q123 | Which 3 companies got the most debt collection complaints last year? | EQUIFAX, INC.; TRANSUNION INTERMEDIATE HOLDINGS, INC.; Experian Information Solutions Inc. | last_year |
| q124 | Did Chase or Bank of America get more complaints this year? | JPMORGAN CHASE & CO. | this_year |
| q125 | What share of Wells Fargo's complaints last year were about mortgages? | 6.35 | last_year |
| q126 | What is the most serious complaint people file? | Attempts to collect debt not owed · Debt was result of identity theft | serious, most_serious_complaints, last_3_years |
| q127 | How many serious complaints were there last year? | 93,636 | serious, last_year |
| q128 | What share of Chase's complaints are serious? | 13.70 | serious, last_3_years |
| q129 | Which checking account providers are the safest? | OPTUM BANK, INC.; ROBINHOOD MARKETS INC.; MORGAN STANLEY & CO. LLC | serious, safest_companies, last_3_years, company_rate_minimum |
| q130 | Is Wells Fargo or Bank of America worse when it comes to serious complaints? | WELLS FARGO & COMPANY | serious, worst_companies, last_3_years |
| q131 | What are the most serious problems people have with debt collectors? | Attempts to collect debt not owed · Debt was result of identity theft; Took or threatened to take negative or legal action · Sued you without properly notifying you of lawsuit; False statements or representation · Impersonated attorney, law enforcement, or government official | serious, most_serious_complaints, last_3_years |
| q132 | Are serious complaints going up? Give the number for each year from 2020 to 2025. | 2020 · 21,621; 2021 · 31,308; 2022 · 35,650; 2023 · 42,334; 2024 · 54,068; 2025 · 93,636 | serious |
| q133 | Which 5 companies got the largest number of serious complaints from older Americans in the last 3 years? | WELLS FARGO & COMPANY; JPMORGAN CHASE & CO.; BANK OF AMERICA, NATIONAL ASSOCIATION; CITIBANK, N.A.; Paypal Holdings, Inc | serious, last_3_years |
| q134 | What share of crypto complaints this year were serious? | 31.85 | serious, crypto, this_year |
| q135 | Which companies are the riskiest when it comes to debt collection? | CCF Intermediate Holdings LLC; Experian Information Solutions Inc.; DISCOVER BANK | serious, worst_companies, last_3_years, company_rate_minimum |
| q136 | Which 3 companies had the most serious complaints about checking accounts last year? | Fidelity National Information Services, Inc. (FNIS); Chime Financial Inc; Early Warning Services, LLC | serious, worst_companies, last_year, company_rate_minimum |
| q137.1 | What are the most serious complaints, which companies have them, and which companies are safe?<br>*part 1: Which 3 high-severity complaint types (Issue and Sub-issue) were filed most in the last 3 years?* | Attempts to collect debt not owed · Debt was result of identity theft; Fraud or scam · (none); Problem with a lender or other company charging your account · Transaction was not authorized | serious, most_serious_complaints, worst_companies, safest_companies, last_3_years, company_rate_minimum, no_product_named |
| q137.2 | *part 2: In each of the 4 largest products of the last 3 years in which at least 1% of complaints are high-severity, which 3 companies have the highest share of high-severity complaints?* | Checking or savings account · Fidelity National Information Services, Inc. (FNIS); Checking or savings account · Early Warning Services, LLC; Checking or savings account · Chime Financial Inc; Credit card · ENCORE CAPITAL GROUP INC.; Credit card · Chime Financial Inc; Credit card · Resurgent Capital Services L.P.; Debt collection · CCF Intermediate Holdings LLC; Debt collection · Experian Information Solutions Inc.; Debt collection · DISCOVER BANK; Money transfer, virtual currency, or money service · WELLS FARGO & COMPANY; Money transfer, virtual currency, or money service · Chime Financial Inc; Money transfer, virtual currency, or money service · NAVY FEDERAL CREDIT UNION |  |
| q137.3 | *part 3: In each of the 4 largest products of the last 3 years in which at least 1% of complaints are high-severity, which 3 companies have the lowest share of high-severity complaints?* | Checking or savings account · OPTUM BANK, INC.; Checking or savings account · ROBINHOOD MARKETS INC.; Checking or savings account · MORGAN STANLEY & CO. LLC; Credit card · Bilt Technologies, Inc.; Credit card · AMERICAN EXPRESS COMPANY; Credit card · Bread Financial Holdings, Inc.; Debt collection · Servicer under contract with Federal Student Aid; Debt collection · TekCollect Inc.; Debt collection · AmeriCollect; Money transfer, virtual currency, or money service · Early Warning Services, LLC; Money transfer, virtual currency, or money service · Winklevoss Exchange LLC; Money transfer, virtual currency, or money service · ROBINHOOD MARKETS INC. |  |
| q138.1 | How many complaints did Wells Fargo get last year, and what were its 3 most common issues?<br>*part 1: How many complaints did WELLS FARGO & COMPANY get last year?* | 19,468 | last_year |
| q138.2 | *part 2: What were the 3 most common issues in WELLS FARGO & COMPANY's complaints last year?* | Managing an account; Incorrect information on your report; Problem with a lender or other company charging your account |  |
| q139.1 | Which state filed the most debt collection complaints last year, and which 3 companies did people there complain about most?<br>*part 1: Which state filed the most debt collection complaints last year?* | TX | last_year |
| q139.2 | *part 2: In that state, which 3 companies got the most debt collection complaints last year?* | EQUIFAX, INC.; TRANSUNION INTERMEDIATE HOLDINGS, INC.; Experian Information Solutions Inc. |  |
| q140.1 | How many crypto complaints have there been this year, and which company got the most of them?<br>*part 1: How many crypto (virtual currency) complaints were received this year?* | 4329 | crypto, this_year |
| q140.2 | *part 2: Which company got the most crypto (virtual currency) complaints this year?* | Block, Inc. |  |
| q141.1 | What's the most common student loan complaint lately, and which company gets it the most?<br>*part 1: What was the most common issue in student loan complaints over the last 12 months?* | Dealing with your lender or servicer | recently |
| q141.2 | *part 2: Which company got the most student loan complaints with that issue over the last 12 months?* | MOHELA |  |
| q142.1 | Which product got the most complaints last month, and what were its 3 most common issues?<br>*part 1: Which product got the most complaints last month?* | Credit reporting or other personal consumer reports | last_month |
| q142.2 | *part 2: What were that product's 3 most common issues last month?* | Incorrect information on your report; Improper use of your report; Problem with a company's investigation into an existing problem |  |
| q143.1 | How many complaints did each of the big banks get last year, and which of them most often failed to respond on time?<br>*part 1: How many complaints did each of JPMORGAN CHASE & CO., BANK OF AMERICA, WELLS FARGO and CITIBANK get last year?* | BANK OF AMERICA, NATIONAL ASSOCIATION · 19,168; CITIBANK, N.A. · 19,792; JPMORGAN CHASE & CO. · 24,458; WELLS FARGO & COMPANY · 19,468 | big_banks, last_year |
| q143.2 | *part 2: Which of those four banks had the lowest share of timely responses last year?* | BANK OF AMERICA, NATIONAL ASSOCIATION |  |
| q144.1 | What share of money transfer complaints are serious, and which money transfer companies are the safest?<br>*part 1: What share of complaints about money transfers, virtual currency or money services in the last 3 years were high-severity?* | 31.08 | serious, safest_companies, last_3_years, company_rate_minimum |
| q144.2 | *part 2: Which 3 money transfer, virtual currency or money service companies had the lowest share of high-severity complaints in the last 3 years?* | Early Warning Services, LLC; Winklevoss Exchange LLC; ROBINHOOD MARKETS INC. |  |
| q145.1 | Not counting the credit bureaus, which company's complaints grew the most last year, and what were its 3 most common issues?<br>*part 1: Apart from Equifax, Experian and TransUnion, which company had the largest increase in complaints from the year before last to last year?* | Block, Inc. | credit_bureaus, last_year |
| q145.2 | *part 2: What were that company's 3 most common issues last year?* | Other transaction problem; Fraud or scam; Unauthorized transactions or other transaction problem |  |
| q146.1 | How many scam complaints were there last year, and which 3 companies got the most of them?<br>*part 1: How many complaints last year had an Issue and Sub-issue that the severity table puts under the fraud_scam rule?* | 11,179 | scams, last_year |
| q146.2 | *part 2: Which 3 companies got the most of those complaints last year?* | Block, Inc.; Early Warning Services, LLC; Paypal Holdings, Inc |  |
| q147.1 | What are the 3 most common complaints from older Americans in the last 3 years, and how many of their complaints were serious?<br>*part 1: What were the 3 most common issues in complaints tagged Older American in the last 3 years?* | Incorrect information on your report; Managing an account; Problem with a company's investigation into an existing problem | serious, last_3_years |
| q147.2 | *part 2: How many complaints tagged Older American in the last 3 years were high-severity?* | 12,350 |  |
| q148.1 | Which credit card companies are the riskiest, and which are the safest?<br>*part 1: Which 3 credit card companies had the highest share of high-severity complaints in the last 3 years?* | ENCORE CAPITAL GROUP INC.; Chime Financial Inc; Resurgent Capital Services L.P. | serious, worst_companies, safest_companies, last_3_years, company_rate_minimum |
| q148.2 | *part 2: Which 3 credit card companies had the lowest share of high-severity complaints in the last 3 years?* | Bilt Technologies, Inc.; AMERICAN EXPRESS COMPANY; Bread Financial Holdings, Inc. |  |
| q149.1 | Apart from the credit bureaus, which company got the most complaints from servicemembers last year, and what did servicemembers complain about most with it?<br>*part 1: Apart from Equifax, Experian and TransUnion, which company got the most complaints tagged Servicemember last year?* | NAVY FEDERAL CREDIT UNION | credit_bureaus, last_year |
| q149.2 | *part 2: What were the 3 most common issues in that company's Servicemember complaints last year?* | Problem caused by your funds being low; Managing an account; Incorrect information on your report |  |
| q150 | Which 3 companies most often publicly disputed the facts in complaints against them over the last 3 years? | LJ Ross Associates; FIRST PORTFOLIO SERVICING INC; Eastern Account Systems of Connecticut, Inc. | last_3_years, company_rate_minimum |

## After the review

If you change a definition or a gold SQL (a tier in the severity table, for example), refreeze. Freezing refuses a changed definitions table without `--force`:

```bash
uv run python -m pipeline                              # reloads definitions/
uv run python eval/freeze.py --dataset full --force
uv run python eval/freeze.py --dataset sample --force
CFPB_DATASET=sample uv run pytest eval -k "not end_to_end"
```

Then re-test s0 to s3 on all 150 questions (about 70 minutes; the 100 took 46 to 49):

```bash
uv run python eval/run.py --note "benchmark v2: 150 questions, definitions approved"
```

The report keeps the earlier runs on the 100 questions as a separate group, and adds a table of accuracy by question set. It also compares each step with the step it builds on, question by question, and marks a change that luck could explain as "within noise".

s0 to s3 are unchanged for the re-test, so their replies to the first 100 questions should mostly repeat the earlier runs. After it, s2's out-of-date about paragraph is fixed as a tweak with its own run of s2 and s3 ([s2's README](../architecture/s2_semantic_layer/README.md#points-to-review)). Then s4 (definitions) can be built and measured against them.
