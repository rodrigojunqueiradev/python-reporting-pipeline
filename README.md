# Python Reporting Pipeline

A complete, end-to-end data pipeline in pure Python: a raw, messy marketing CSV goes in, and two self-contained HTML reports plus a documented cleaning log come out. One command, no BI tool, no license.

```
python -m reporting_pipeline --input data/raw_marketing_data.csv --config config.yaml --output report.html
```

**What this is:** an automated reporting pipeline built with pandas, matplotlib and Jinja2, designed for recurring dirty data exports. Each run produces two editions of the same report: a documentation edition with the full cleaning log for whoever owns the data, and a stakeholder edition with just the results for whoever reads them.

**What this is not:** not a dashboard, not a notebook, not a web app, not interactive, not machine learning. The output is a static HTML file you can email, archive or open offline, and it will look identical every time.

## Quickstart

```bash
python -m venv .venv && source .venv/Scripts/activate   # on Linux/macOS: .venv/bin/activate
pip install -r requirements.txt
python scripts/generate_data.py --outdir data && python -m reporting_pipeline --input data/raw_marketing_data.csv --config config.yaml --output report.html
```

Open `report.html` (documentation edition) or `stakeholder_report.html` (stakeholder edition) in any browser. A finished example of every output is committed in [`examples/`](examples/): the raw CSV, the [documentation report](examples/report.html), the [stakeholder report](examples/stakeholder_report.html) and the [cleaning log](examples/cleaning_log.json).

## The problem this solves

Marketing teams receive recurring exports (ad platforms, agencies, spreadsheets) that are never clean: mixed date formats, currency-formatted numbers, duplicated rows, typos in channel names, missing values written five different ways. The usual options are painful:

* clean it by hand in a spreadsheet, every single week;
* buy and maintain a BI tool license for what is essentially one recurring report.

This pipeline is the third option: a scripted, tested, configurable transformation that turns the raw export into a client-ready report with one command. Because every cleaning step is logged with before/after samples, the report is auditable: the reader sees exactly what was wrong with the data and what was done about it. That transparency is the core feature, not an afterthought.

**Who it is for:** anyone with a recurring, messy tabular export who needs an automatic, trustworthy report without a BI platform.

## Pipeline architecture

The pipeline is six small modules, each with a single responsibility, executed in order by the CLI (`reporting_pipeline/__main__.py`):

| Stage | Module | Responsibility |
|-------|--------|----------------|
| 1. Ingestion | `ingest.py` | Read CSV or Excel with every column as text, validate column names against the configured schema, fail loudly and clearly on mismatch. |
| 2. Diagnosis | `quality.py` | Detect and catalogue every data problem without fixing anything: an inventory of findings with counts and examples. |
| 3. Cleaning | `clean.py` | The heart of the project. Ten deterministic rules, one per problem class, each individually switchable in the config and each producing a structured log entry. Nothing is corrected silently. |
| 4. Transformation | `transform.py` | Derived columns (week start, month), optional reporting window, deterministic sorting. |
| 5. KPIs | `kpis.py` | Totals, ratios, channel comparison, weekly/monthly trend, campaign ranking. Every division is safe: a zero denominator yields "n/a", never a crash. |
| 6. Output | `report.py` | Render two editions of one self-contained HTML report (Jinja2 with autoescape, matplotlib PNG charts embedded as base64) and persist the cleaning log as JSON. |

Everything is read as text at ingestion on purpose. Marketing exports routinely mix `R$ 1.234,56`, `1,234.56` and `N/A` inside numeric columns; letting a CSV reader guess types would corrupt values before the cleaning step ever sees them. The pipeline owns every type conversion, and each conversion is logged.

## The cleaning step, rule by rule

Each rule below maps to one function in `reporting_pipeline/clean.py`, one toggle in `config.yaml`, one planted problem class in the synthetic dataset and one test in `tests/test_cleaning.py`. Rules run in a fixed order because later rules depend on earlier ones (numbers must be parsed before impossible values can be detected, for example).

### 1. Trim whitespace and normalize casing

* **Real-world problem:** hand-edited spreadsheets accumulate stray spaces and inconsistent casing. `" Meta "` and `"Meta"` silently become two different channels in any groupby.
* **Detection:** any cell that differs from its trimmed, space-collapsed form; campaign labels that differ from their title-cased form.
* **Correction:** strip surrounding whitespace on every column, collapse repeated internal spaces, convert campaign names to title case.
* **Example:** `"  PROMO BLAST  "` becomes `"Promo Blast"`.

### 2. Standardize date formats

* **Real-world problem:** exports from different tools (or different people) mix ISO dates, `dd/mm/yyyy` and textual dates in the same column, which breaks sorting and time aggregation.
* **Detection:** each value is parsed against the accepted format list in `config.yaml` (`%Y-%m-%d`, `%d/%m/%Y`, `%d %b %Y`), tried in order.
* **Correction:** every value is converted to a real calendar date. Rows whose date matches no accepted format are dropped and logged rather than guessed.
* **Example:** `"05/01/2026"` and `"5 Jan 2026"` both become `2026-01-05`.

### 3. Canonicalize channel names

* **Real-world problem:** the same channel arrives as `Google Ads`, `google ads`, `GOOGLE_ADS` and the typo `Gogle Ads`. Reports then split one channel's budget across four phantom channels.
* **Detection:** labels are normalized (lowercased, trimmed, underscores as spaces) and compared against the canonical channel list; leftovers are checked against a configurable alias map, which is where known typos live.
* **Correction:** matched labels are rewritten to the canonical spelling. Unknown labels are kept and logged by default (configurable to drop), so a genuinely new channel is never silently thrown away.
* **Example:** `"GOOGLE_ADS"` becomes `"Google Ads"`; `"Gogle Ads"` is fixed via the alias map.

### 4. Handle missing values

* **Real-world problem:** missing data arrives in disguises: empty cells, `N/A`, a lone hyphen, the word `null`. Each disguise defeats naive parsing differently.
* **Detection:** case-insensitive match against the configurable marker list after trimming.
* **Correction:** missing metric cells become `0`, read as "no activity recorded", which is the correct interpretation for additive marketing metrics (the alternative, dropping the row, would silently delete the row's valid metrics too). Rows missing a channel or campaign identifier are dropped, because their numbers cannot be attributed to anything.
* **Example:** a conversions cell containing `"N/A"` becomes `0`.

### 5. Strip currency formatting

* **Real-world problem:** money columns come formatted for humans (`R$ 1.234,56`, `$1,234.56`), which makes them text, not numbers.
* **Detection:** presence of currency signs (R$, $, euro, pound) or non-breaking spaces in the spend and revenue columns.
* **Correction:** currency dressing is removed, leaving digits and separators for the next rule. The two-step split keeps each rule single-purpose and independently testable.
* **Example:** `"R$ 1.234,56"` becomes `"1.234,56"`.

### 6. Normalize decimal separators

* **Real-world problem:** Brazilian and US number formats coexist in the same column: `1.234,56` and `1,234.56` are the same amount written two ways, and `123,45` is a decimal comma.
* **Detection and correction:** deterministic rules, applied per value. When both separators are present, whichever appears last is the decimal separator. Comma-grouped digits (`1,234`) are thousands separators. A single comma followed by one or two digits is a decimal comma. Everything is rewritten to plain dot-decimal notation.
* **Example:** `"1.234,56"` becomes `"1234.56"`; `"987,65"` becomes `"987.65"`.

### 7. Convert text to real numbers

* **Real-world problem:** digit grouping (`12,345` impressions) forces a whole column to text, so nothing can be summed or averaged.
* **Detection:** count columns matching the grouped-digits pattern; after conversion, any value that still fails to parse.
* **Correction:** grouping is removed, all five metric columns are cast to real numeric types (integers for counts, floats for money). Residual unparseable values are logged and replaced with the configured fill instead of crashing the run.
* **Example:** `"12,345"` becomes the integer `12345`.

### 8. Remove duplicate rows

* **Real-world problem:** re-exports and copy-paste sessions produce exact duplicate rows, and sometimes near-duplicates: the same (date, channel, campaign) key with slightly different numbers. Both silently inflate every total.
* **Detection:** exact duplicates across all columns; then repeated (date, channel, campaign) keys.
* **Correction:** exact copies are dropped; for key conflicts the first occurrence in the file is kept. "First wins" is a deliberate, deterministic choice (the earliest record in an export is typically the original) and every dropped row is logged.
* **Example:** two rows for `(2026-02-10, Meta, Retargeting Warm)` with spend `120.00` and `132.00`: the first is kept, the second is dropped and logged.

### 9. Fix impossible values

* **Real-world problem:** manual entry produces rows that violate funnel logic: negative spend, more clicks than impressions, more conversions than clicks. Any KPI computed from them is nonsense.
* **Detection:** three vectorized comparisons after numeric coercion.
* **Correction:** negative spend is treated as a sign-entry error and made positive; clicks are capped at impressions; conversions are capped at clicks. Capping is the most conservative correction that restores consistency, and every change is logged with before/after values.
* **Example:** a row with 5,000 impressions and 10,000 clicks has clicks corrected to 5,000.

### 10. Correct extra-digit outliers

* **Real-world problem:** one extra typed zero turns 21,000 impressions into 210,000 and quietly ruins every average and trend above it.
* **Detection:** a value is flagged only when it is at least 8x the median of its own campaign AND dividing it by ten lands within 2x of that median (both thresholds configurable). The double condition targets the specific "extra digit" signature.
* **Correction:** the value is divided by ten. Anything less clear-cut is left untouched: the rule prefers false negatives over silent data mangling.
* **Example:** `208,150` impressions in a campaign whose median is `20,815` becomes `20,815`.

## KPI definitions

Every ratio uses safe division: a zero or missing denominator yields "n/a" in the report (and `None` internally), never an exception and never infinity.

| KPI | Formula | Meaning |
|-----|---------|---------|
| CTR | clicks / impressions | Share of impressions that were clicked. |
| CPC | spend / clicks | Average cost of one click. |
| CPM | spend / impressions x 1000 | Cost per thousand impressions. |
| Conversion rate | conversions / clicks | Share of clicks that converted. |
| CPA | spend / conversions | Average cost of one conversion. |
| ROAS | revenue / spend | Revenue returned per unit of spend. |

The report also includes totals per channel, a weekly (or monthly) trend, and top/bottom campaigns by ROAS. Campaigns below a configurable spend threshold are excluded from the ranking so that a campaign with two dollars of spend cannot top the list.

## Design decisions

* **Pure Python, no BI tool.** The target use case is a recurring report from a recurring export. A scripted pipeline is versionable, testable, diffable and runs anywhere Python runs; a BI license is none of those things.
* **Static matplotlib charts, not an interactive library.** The report must be a single file that renders identically in any browser, in email clients and in archives, with zero external assets and zero JavaScript. Static PNGs embedded as base64 guarantee that; interactivity would add fragility without serving the reporting use case.
* **Aggregated data only, no PII (privacy by design).** The pipeline operates at (date, channel, campaign) granularity. There is no user-level data anywhere: nothing to anonymize, nothing to leak, no personal-data compliance surface at all. This is a deliberate scope decision, not an accident.
* **Everything is configurable.** Column mapping, channel list and aliases, every cleaning rule (individually switchable), thresholds, reporting window, ranking rules and output paths all live in `config.yaml`. Pointing the pipeline at a different export means editing the config, not the code.
* **One pipeline, two audiences.** Every run renders two editions of the report from the same template, the same numbers and the same charts. The documentation edition includes the full cleaning log for whoever is accountable for the data; the stakeholder edition swaps that section for a one-line footer note ("N rows adjusted across M cleaning rules") so decision-makers get the results without the plumbing. A single template with a conditional section, rather than two templates, means the editions cannot drift apart over time.
* **Everything is tested and deterministic.** The synthetic generator writes a manifest mapping every planted problem to its exact rows, and the cleaning tests use it as ground truth: one test per rule. A dedicated test runs the entire pipeline twice and asserts the outputs are byte-for-byte identical. The config supports a fixed report timestamp precisely to make that guarantee testable. Scope, stated honestly: byte-for-byte equality is guaranteed within the same environment (same machine, same Python interpreter, same library versions). Across different machines, the synthetic dataset is still byte-identical thanks to the fixed seed, but the matplotlib PNGs can differ with the installed font stack, so the reports there are equivalent rather than bit-equal.
* **Cleaning is documented output, not a side effect.** The cleaning log (JSON and a human-readable report section) is a first-class deliverable. A report a client cannot audit is a report a client cannot trust.

## Data

All data in this repository is **100% synthetic**, generated by `scripts/generate_data.py` with a fixed random seed (42). The generator builds a clean dataset of roughly 90 days x 4 channels x 12 campaigns, then plants the ten documented classes of dirt into disjoint rows and writes a JSON manifest recording exactly what was planted where. No real accounts, no real campaigns, no personal data.

```bash
python scripts/generate_data.py --outdir data --seed 42
```

## Project layout

```
reporting_pipeline/     the pipeline package (ingest, quality, clean, transform, kpis, report, CLI)
scripts/generate_data.py  synthetic dirty-data generator + manifest
templates/report.html.j2  the report template, both editions (Jinja2, autoescape on)
tests/                  pytest suite: schema, one test per cleaning rule, KPIs, report editions, determinism
examples/               committed sample outputs: raw CSV, manifest, both report editions, cleaning log
config.yaml             all knobs in one place
```

## Running the tests

```bash
python -m pytest tests/
```

32 tests: schema validation, one test per cleaning rule (driven by the generator manifest), every KPI including division-by-zero cases, the two report editions (content and shared state), and byte-for-byte determinism of the full pipeline in the same environment.

## Explicit non-goals

* **Not a dashboard.** No live filters, no drill-downs. It is a report: a snapshot meant to be read, sent and archived.
* **Not a notebook.** There is no exploratory narrative; this is a package with a CLI, a config and a test suite.
* **Not a web app.** Nothing to deploy, no server, no accounts. The output opens from the file system.
* **Not machine learning.** Every rule is explicit, deterministic and explainable to a non-technical reader.
