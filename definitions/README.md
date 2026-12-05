# Definitions

> **Status: draft, used provisionally since 2026-12-05.** Drafted by Claude for Mrunal Shah, to be **approved by Mrunal and Mark**. The benchmark's answers already follow this draft, so the 50 real-user questions could be frozen and tested. Approving it as it is changes nothing; changing it means refreezing the answers (see [How to change it](#how-to-change-it)). No architecture reads these files yet.

Users' questions use vague words: "last year", "the big banks", "serious", "the safest companies". Each could mean several things, so a question has one right answer only once the meaning is written down. Two files do that:

| File | What it defines |
|---|---|
| [terms.yaml](terms.yaml) | every vague word the benchmark's questions use (18 terms), each with one meaning, what it gives on the current snapshot, and the SQL that applies it |
| [issue_severity.csv](issue_severity.csv) | which complaints are **serious**: a tier for every Issue and Sub-issue pair |

**How they are used.** The pipeline (`python -m pipeline`) loads every CSV here into schema `definitions` of each dataset's database: `definitions.issue_severity`, every column text, with the files' fingerprint in `definitions._load_info`. The benchmark's gold SQL reads that table. A case that uses a vague word lists it under `needs` in [eval/cases.yaml](../eval/cases.yaml), and its gold SQL follows the meaning in terms.yaml. s0 to s3 don't see either file; s4 (definitions) is planned to give them to the LLM.

## Severity of complaint issues

[issue_severity.csv](issue_severity.csv) defines what a **serious** complaint is. It has one row for every Issue and Sub-issue pair in the raw data: 442 pairs, written exactly as CFPB wrote them, old (pre-2017) names included. Each row has a **tier** (high, medium or low), the **rule** that set it, and the rule's **reason**.

The insight questions need this definition: "what is the most serious complaint?", "which companies have the most serious complaints?", "which have the fewest?". The LLM must not invent the definition, and the benchmark's gold answers must use the same one. So people approve it, and the table holds it as data, not code.

### Decisions it carries (2026-12-04)

- **Tiers are set per Issue *and* Sub-issue.** Identity-theft debts sit under "Attempts to collect debt not owed". Keyword rules fail: "Credit monitoring or identity theft protection services: Billing dispute for services" contains "identity theft" but is a billing dispute.
- **"The information or debt isn't mine" is medium** (rule `not_mine`). This covers "Information belongs to someone else" (4.9M complaints in the last 3 years, a third of them), "Credit inquiries you don't recognize" and "Debt is not yours". Each may be identity theft or a mixed credit file, but none is verified.
- **The Older American and Servicemember tags don't change severity.** They describe the consumer, not the problem, and stay available as filters.
- **Monetary relief isn't severity.** It is the company's response, so answers show it alongside.
- **A company's seriousness is a rate, not a sum:** the share of its complaints that are high, among companies with at least 500 complaints in the window. Ties are broken by the medium share, then by the number of complaints. A weighted sum would rank the biggest companies first, whatever their complaints. With tiers far apart (your "×1000"), a weighted average gives exactly this order.

### Tiers and rules

| Tier | Rules | Meaning |
|---|---|---|
| **high** | `fraud_scam`, `identity_theft`, `unauthorized_transaction`, `lost_stolen_money`, `home_vehicle_loss`, `property_damage`, `illegal_collection_action`, `false_criminal_threat` | The consumer lost money, property or their identity, or faces serious legal harm: fraud, theft, foreclosure, repossession, illegal collection actions and false criminal threats |
| **medium** | `not_mine`, `report_error`, `report_misuse`, `dispute_not_fixed`, `fraud_protection_failed`, `debt_not_owed`, `wrong_amount`, `charge_dispute`, `collection_harassment`, `collection_threat`, `fees_interest`, `payments_mishandled`, `money_unavailable`, `hardship`, `loan_terms_changed`, `payoff_problem`, `service_not_delivered`, `unsolicited_credit`, `privacy`, `financial_error`, `mixed_old_issue` | Money or credit harmed or put at risk by an error, a charge or an improper practice, without fraud or theft |
| **low** | `customer_service`, `advertising_disclosures`, `application`, `report_access`, `dispute_process`, `account_use`, `product_terms`, `collection_paperwork`, `personal_info`, `loan_transferred`, `other` | Service, information or process problems with no direct money harm |

Each rule's full reason is in the CSV.

Counts on the full snapshot (19,028,339 complaints to 2026-11-09; the last 3 years run from 2023-11-10):

| Tier | Pairs | Complaints, all years | Last 3 years |
|---|--:|--:|--:|
| high | 56 | 428,488 (2.3%) | 235,021 (1.6%) |
| medium | 220 | 15,826,638 (83.2%) | 12,576,334 (85.4%) |
| low | 166 | 2,773,213 (14.6%) | 1,912,989 (13.0%) |

Medium is most of the data because most complaints are credit-report disputes. That is why companies are ranked by the high share, with the medium share as context.

### Review these first

1. **Credit reporting has almost no high tier.** Credit reporting holds 89% of the last 3 years' complaints (13.1M), but only 3 of them are high: card complaints filed under credit reporting. Of its 146 companies with at least 500 complaints, 143 are at 0% high, and JPMorgan Chase, Capital One and TransUnion have 1 each. So "the most serious credit reporting companies" are decided by those 3 stray complaints, and "the safest" by the medium share. A question that names no product now leaves credit reporting out (option B in [eval/REVIEW.md](../eval/REVIEW.md), chosen by Mrunal on 2026-12-05). So this matters only for a question about credit reporting by name, and the benchmark has none. If identity theft should show there, these are the candidates for high:
   - "Information belongs to someone else", which was decided as medium;
   - "Credit inquiries on your report that you don't recognize": 696,902 complaints in the last 3 years.
2. **Debt collection threats.** Rated high (`false_criminal_threat`, `illegal_collection_action`):
   - threats of arrest, jail or deportation;
   - saying not paying is a crime, or posing as an official;
   - telling the consumer not to answer a lawsuit;
   - suing without notice or in the wrong state;
   - seizing property or exempt funds.

   Rated medium: threats to damage credit (102,359) and to sue on old debt (5,518).
3. **Repossession.** Rated high when it is done or under way. "Notice to repossess" (1,663) is medium, and so is "Voluntary repossession" (1,642, as `hardship`).
4. **Unrequested credit.** "Received a loan you didn't apply for" is high, because a debt was created. "Sent card you never applied for" is medium, because a card isn't a debt until it's used. "Fraudulent loan" is high (`fraud_scam`).
5. **"Unauthorized transactions or other transaction problem"** (13,760) is high, although the name also covers other transaction problems.
6. **"Can't stop withdrawals from your account"** (1,560) is medium: money is taken, but often for a real debt.
7. **Fraud alerts or security freezes that don't work** (42,649) are medium (`fraud_protection_failed`).
8. **Dispute delays are low** (`dispute_process`): for example, "Investigation took more than 30 days" (962,828). "Their investigation did not fix an error on your report" (1,291,673) is medium.
9. **Collection harassment is medium:** repeated calls, abusive language, contacting employers. **Collection paperwork is low:** "Written notification about debt" (156,842).
10. **"Personal information incorrect"** (304,322) is low.
11. **Old combined issues are medium** (`mixed_old_issue`). The largest is "Loan modification,collection,foreclosure" (112,294), which mixes foreclosure with lesser problems. These affect only all-years questions: none occur in the last 3 years.

### What the draft produces

The last 3 years, companies with at least 500 complaints in each product, ranked by high share:

| Product (complaints, last 3 years) | Highest high share | Lowest high share |
|---|---|---|
| Credit reporting (13.1M) | JPMorgan Chase, Capital One, TransUnion: 1 high complaint each (see point 1) | the other 143 at 0%, so the lowest medium share decides: Checkr, Credit Karma, FISERV |
| Debt collection (716k) | CCF Intermediate Holdings 27.6%, Experian 25.2%, Discover Bank 24.3% | Servicer under contract with Federal Student Aid 3.3%, TekCollect 6.4%, AmeriCollect 6.5% |
| Credit card (257k) | Encore Capital 33.8%, Chime 28.8%, Resurgent Capital 26.8% | Bilt 7.3%, American Express 8.4%, Bread Financial 9.9% |
| Checking or savings (220k) | FNIS 37.2%, Early Warning Services (Zelle) 26.7%, Chime 24.4% | Optum Bank 3.6%, Robinhood 4.2%, Morgan Stanley 4.3% |

## How to change it

**A severity row.** Edit the row in the CSV: the tier, the rule and a reason. If no rule fits, add one to the table above with its reason. Then reload and refreeze:

```bash
uv run python -m pipeline                                  # reloads definitions/ into every dataset you build
uv run python eval/freeze.py --dataset full --force
uv run python eval/freeze.py --dataset sample --force
```

Freezing refuses without `--force`: the frozen answers record the definitions' fingerprint, and a changed row moves answers whose gold SQL is unchanged. The benchmark also refuses to score while the loaded definitions differ from the files here. That way a change is always on purpose, never a silent change of the truth earlier runs were scored against.

**A term in terms.yaml.** Edit its meaning, then edit the gold SQL of every case that `needs` it (search `eval/cases.yaml` for the term) and freeze both datasets. Gold SQL doesn't read terms.yaml, so the edited gold SQL is what changes the answers.

After either change, rerun every architecture: the report compares only runs scored against the same definitions. Steps s4 (definitions) and s5 (ready tables) are planned to read the same files, so the LLM and the gold answers share one meaning.
