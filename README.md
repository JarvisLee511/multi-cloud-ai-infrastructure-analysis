# Multi-Cloud AI Infrastructure Market Analysis

> Head-to-head market intelligence on **AWS vs. Azure vs. GCP** — an automated GPU and
> cloud price tracker, ten years of market history rebuilt from filings, and seven
> interactive dashboard pages.

`Python` · `pandas` · `Plotly` · `JavaScript` · `SQLite` · `Tableau` · `GitHub Actions` · public APIs · web scraping · BI dashboards

**Che-Wei Lee** — M.S. in Data Analytics Engineering, Northeastern University

## Highlights

- **A live longitudinal dataset, not a one-off pull.** A scheduled GitHub Actions job
  snapshots GPU/accelerator list prices from all three clouds' public APIs every week —
  so far <!-- fact:history -->**144,589 price points across 28 weekly snapshots** (weeks of 2026-06-08 to 2026-12-21)<!-- /fact -->,
  and still growing. The price-tracker figures in this README are refreshed from the data on
  every run.
- **Region by region, like for like.** The same machine (a whole 8x H100 node, say, host VM
  included) priced in every market all three clouds sell it in, with regional premiums,
  spot discounts, a chained price index and a launch timeline; plus general cloud costs
  (VMs, object storage, egress tiers) and a workload calculator for any market.
- **Ten years of market share, revenue, growth and operating margin** compiled
  quarter-by-quarter from SEC filings and analyst releases, with a source URL on
  every data point.
- **Seven interactive dashboard pages** — GPU prices by region, price trends, cloud costs,
  market history, regional deep-dive, event study, and forecast — with linked filters and a
  table view behind every chart. The event study, A/B test sizing, forecast window and
  momentum weights recompute in the browser; everything is built from the repository's own
  data. Every page reads in English or Traditional Chinese (繁體中文, Taiwan usage): the
  switch in the top bar changes text, charts and tables in place, and `?lang=zh` links
  straight to the Chinese.
- **Benchmarked the three clouds** on service ecosystems (460 native services,
  17 AI services), global footprint (134 regions), GPU availability and pricing.
- **Key result:** AWS leads the ecosystem, Azure has the broadest global reach, and
  GCP is the fastest grower — market share up from **11% in 2024 Q1 to 16% in 2026 Q3**
  (Synergy Research, source-cited in [`data/market_history/`](data/market_history/)).
- **Scored its own forecast.** The June forecast was frozen before new quarters arrived and
  scored on 2026 Q2–Q3: it beat a naive last-value forecast in 5 of 5 checks, yet every actual
  landed above its 95% band, because cloud growth accelerated past its own trend (Google Cloud
  +103% YoY, AWS +39%, Azure +48% in 2026 Q3).
- **Caught and corrected its own headline bug.** For five months the tracker counted
  Google's discounted Dynamic Workload Scheduler prices as on-demand, which made Google look
  like the cheapest H100 cloud ($4.20/GPU-hr). Priced like for like, a whole 8x H100 node
  with its host costs <!-- fact:h100 -->$6.88 per GPU-hour at AWS, $10.98 at Google Cloud and $12.29 at Azure (week of 2026-12-21)<!-- /fact -->.
  Labels are now re-derived from SKU text for the whole history, and new validation gates
  fail the run if it happens again (see [Data quality and corrections](#data-quality-and-corrections)).
- Plus a **SQLite star schema** with 10 window-function analyses that reproduce the pages'
  numbers (tested), and three Tableau dashboards from the original study.

## Overview

Compares the three major public clouds across **service ecosystems, AI offerings,
GPU/accelerator infrastructure, global region footprint, and market share**. The
original study scraped and cleaned provider documentation into an analysis-ready
dataset (`cleaned_data/`, ~9.8K rows) and visualised it in Tableau; the project then
grew a live pipeline that keeps collecting. Full write-up of the original study:
**`Project_Report.pdf`**.

---

## 🔴 Live: AI Cloud GPU Pricing Tracker

- **GPU Prices by Region: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/>** — pick a machine class (a whole 8x H100 node, a single H100, 8x B200 and more) and every pane follows: the price in each market at all three clouds, a map of the regions that sell it, regional premiums and spot discounts. Latest numbers: [`docs/LATEST.md`](docs/LATEST.md)
- **Price Trends: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/trends.html>** — a chained matched-item price index (so a new region or SKU entering the list cannot pass for a price move), the cheapest machine of each class week by week, how often list prices change, and a timeline of launches and exits.
- **Cloud Costs: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/cloud.html>** — a general-purpose VM, object storage and internet egress priced in every region, and a workload calculator that prices a month of GPU hours, VMs, storage and egress with each provider's volume tiers.
- **Market History 2016–2026: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/market.html>** — ten years of cloud market share, revenue, growth, and operating margin, compiled quarter-by-quarter from SEC filings and analyst press releases ([data + methodology](data/market_history/)). Every data point carries its source URL.
- **Regional Deep-Dive: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/regional.html>** — who wins where, and why: developer adoption by country/region (Stack Overflow survey microdata), the China market structure (Canalys/IDC), and Europe's 29%→15% local-provider story (Synergy).
- **Event Study & Experiments: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/analysis.html>** — did ChatGPT bend the revenue curve? An interrupted time series you can re-fit by provider and pre-period, the capex supercycle from SEC XBRL, and a fully designed A/B experiment with a live sample-size calculator (power analysis, SRM check, z-test — simulated data, clearly labeled).
- **Outlook & Pulse: <https://jarvislee511.github.io/multi-cloud-ai-infrastructure-analysis/outlook.html>** — 12-quarter revenue forecast with stated assumptions and an adjustable fit window, a documented AI Momentum Index whose weights you can change, and an auto-generated market brief that refreshes with every run.

An automated pipeline (GitHub Actions) snapshots **GPU/accelerator list prices across all three clouds** every week, and **general cloud prices** (VM, object storage, egress) since 2026-12-23, then rebuilds the pages. It runs daily and collects whatever the current week is still missing, so a failed run is retried the next day:

- **Azure** — public Retail Prices API (pay-as-you-go + Spot, Linux, all N-series GPU families; VMs, Blob Storage, bandwidth)
- **AWS** — Vantage mirror of the official AWS Price List (on-demand + spot, Linux) and AWS's public price files (S3, data transfer)
- **GCP** — Cloud Billing Catalog API (on-demand + spot, per-GPU SKUs plus the host vCPU and RAM a GPU VM is billed with; Cloud Storage, egress)

Each weekly snapshot adds <!-- fact:week -->5,755 price points in 131 full regions<!-- /fact --> (H100 / H200 / B200 / A100 / MI300X and more) to a growing longitudinal dataset in [`data/pricing_history/`](data/pricing_history/) — tracking the AI-compute price war as it happens. Collection started **2026-06-10**.

Code: [`pricing_tracker/`](pricing_tracker/) · Workflow: [`.github/workflows/pricing-tracker.yml`](.github/workflows/pricing-tracker.yml)

### Data quality and corrections

Raw snapshots in `data/pricing_history/` are kept exactly as collected. Price types, model
names and GPU counts are re-derived from the SKU text every time the history is consolidated
([`pricing_tracker/labels.py`](pricing_tracker/labels.py)), so a labelling fix reaches every
week without editing raw files. Problems found and fixed in audits in November and December 2026:

| Problem | Effect | Fix |
|---|---|---|
| Google's Dynamic Workload Scheduler (DWS) SKUs report usageType `OnDemand` but are discounted capacity you queue for or book | 6,958 rows counted as on-demand; Google looked cheapest for H100 ($4.20), H200 and B200 | separate price types `dws_duration` / `dws_calendar`; a gate fails the run if a DWS or Spot SKU is ever labelled on-demand |
| 66 Google B200 rows say "Spot Preemptible" with usageType `OnDemand` | spot prices in the on-demand floor | the description wins |
| Upstream AWS dataset labelled Trainium as "AWS Inferentia", then blanked it, then set GPU = 0 from 2026-07-13 | AWS's own chips dropped out of the tracker for 16 weeks | chips identified from the instance family with per-size chip counts; a gate fails the run when a common model disappears |
| 690 of 2,204 Azure rows in the latest week (GB200, MI300X, several H100 variants among them) had no GPU count | no per-GPU price, so they were missing from every floor | counts added for 604; the remaining 86 (NC A10 v4, NGads V620, ND40s_v2) have no documented count and stay out of per-GPU comparisons; a gate fails the run if a frontier GPU lacks one |
| Azure published $0.0005–$0.06 per GPU-hour for A10s in ukwest and T4s in spaincentral (2026-08-03 to 08-17) | 60 false lows in the history | prices under 5% of the week's median for that provider, GPU and price type are excluded from analysis (kept in the raw files) |
| No snapshot for the week of 2026-10-05 (the scheduled runner never started) | a permanent gap: prices are point-in-time | the job runs daily and collects whatever the current week is still missing ([`collection_plan.py`](pricing_tracker/collection_plan.py)) |
| Azure's price API rate-limited the run (HTTP 429) in the weeks of 2026-11-30 and 2026-12-07, and nothing retried | two weeks of Azure prices lost | the fetchers wait out rate limits, and the daily run collects any provider still missing for the week |
| Region counts included 67 AWS edge zones; Google files spot prices under different SKU names; Google's GPU prices left out the host VM that AWS and Azure prices include | AWS's footprint overstated, no Google spot prices, Google compared on a cheaper basis | full regions only ([`regions.py`](pricing_tracker/regions.py)); Google's spot SKUs matched; machines compared whole, Google's priced as GPUs + vCPUs + RAM ([`classes.py`](pricing_tracker/classes.py)) |

`tests/` covers each of these with the real SKU strings (`python -m pytest tests`).

### SQL layer

The tracker data also ships as a **SQLite star schema**, cleaned by the same functions as the
pages, so a query and a number on the site agree ([`tests/test_sql.py`](tests/test_sql.py)
checks that they do):

- **dimensions** — `dim_provider` · `dim_region` (geo-enriched; full region vs. edge, local or
  government zone; market) · `dim_gpu` (vendor-tagged) · `dim_class` (like-for-like machines)
- **facts** — `fact_gpu_price` (weekly, with flags for the prices the pages leave out) ·
  `fact_class_price` (whole machines, host VM included) · `fact_general_price` (VM, storage
  and egress, with volume tiers) · `fact_quarterly_financials` · `fact_market_share`

```bash
python sql/build_db.py      # builds data/cloud_market.db
```

[`sql/analysis_queries.sql`](sql/analysis_queries.sql) contains 10 ready-to-run analyses built on
window functions (`ROW_NUMBER`, `DENSE_RANK`, `LAG`, `LEAD`, `FIRST_VALUE` / `LAST_VALUE`),
self-joins and conditional aggregation: like-for-like price floors, a chained matched-item
price index that reproduces the Trends page, spot discounts, regional premiums, the cheapest
places to rent each machine, vendor mix, revenue growth, tiered egress costs, and a
VM-by-market comparison.

---

## Objectives

1. **Compare cloud service ecosystems** — breadth and composition of service portfolios (compute, storage, database, networking, security, analytics, AI/ML).
2. **Analyze AI service availability** — managed ML platforms, generative AI, data-science tools, and AI infrastructure across providers.
3. **Evaluate GPU infrastructure & pricing** — availability, specs, and pricing of GPU/accelerator resources.
4. **Examine global infrastructure distribution** — region/location coverage and regional expansion patterns.
5. **Develop interactive BI dashboards** — Tableau dashboards to explore market trends and generate actionable insights.

**Scope:** Limited to publicly available information from AWS, Azure, and GCP. Excludes proprietary enterprise pricing and private deployments, and other providers (OCI, Alibaba Cloud, IBM Cloud).

---

## Repository Structure

```
multi-cloud-ai-infrastructure-analysis/
├── README.md                ← this file
├── design.md                ← the site's design system: tokens, type, chart rules
├── Project_Report.pdf       ← full 16-page written report on the original study
├── Tableau.twb              ← Tableau workbook (the three dashboards)
│
├── pricing_tracker/         ← the live pipeline
│   ├── fetch_aws.py / fetch_azure.py / fetch_gcp.py / fetch_general.py
│   ├── collection_plan.py   ← which datasets the current week still needs
│   ├── labels.py            ← price types, model names, GPU counts derived from SKU text
│   ├── regions.py           ← full regions vs. edge zones, and the market each one is in
│   ├── classes.py           ← like-for-like machine classes, host VM included
│   ├── general.py           ← VM, storage and egress prices by region
│   ├── insights.py          ← price index, regional premiums, launches and exits
│   ├── export_data.py       ← docs/data/*.json, the data the pricing pages draw
│   ├── build_report.py      ← the three pricing pages, LATEST.md, the README's live numbers
│   ├── build_market_report.py / build_regional_report.py
│   ├── build_analysis_report.py / build_outlook.py
│   ├── ab_experiment.py     ← the designed A/B experiment (simulated data, labelled)
│   ├── theme.py             ← page shell and chart theme shared by all seven pages
│   ├── common.py            ← shared IO + region/GPU enrichment
│   └── run_all.py           ← what the scheduled workflow calls
│
├── docs/                    ← the seven published pages (GitHub Pages)
│   ├── index.html           ← GPU prices by region
│   ├── trends.html          ← price index + launch timeline
│   ├── cloud.html           ← general cloud costs + workload calculator
│   ├── market.html          ← market history 2016–2026
│   ├── regional.html        ← regional deep-dive
│   ├── analysis.html        ← event study + experiments
│   ├── outlook.html         ← forecast + AI Momentum Index
│   ├── assets/              ← the shared stylesheet and scripts
│   ├── data/                ← gpu.json + cloud.json, rebuilt each run
│   └── LATEST.md            ← latest numbers, refreshed each run
│
├── sql/                     ← SQLite star schema + 10 analysis queries
├── data/
│   ├── pricing_history/     ← weekly GPU price snapshots (the longitudinal set)
│   ├── general_history/     ← weekly VM, storage and egress prices (since 2026-12-23)
│   ├── market_history/      ← quarterly financials, every row sourced
│   └── regional/            ← developer adoption by country (Stack Overflow survey) + analyst shares
├── notebooks/               ← the original study: collection → cleaning → analysis (01–13)
├── cleaned_data/            ← analysis-ready CSV outputs (see data dictionary)
├── msft_data/ · secdata/    ← raw filings pulled for the market-history series
└── images/                  ← exported Tableau dashboards + collection screenshot
```

---

## Data Sources

| Domain | Source | Method |
|---|---|---|
| Global infrastructure (regions / locations) | AWS, Azure, GCP global-infrastructure pages | Web scraping (`requests` + `BeautifulSoup`) |
| GPU / accelerator availability & pricing | Provider pricing & accelerator pages | Web scraping + manual compilation |
| Native service catalogs | Provider product/service listings | Web scraping + auto-classification |
| AI services | Provider AI/ML product pages | Compiled & enriched |
| Marketplace service catalogs | Provider marketplaces | Compiled |
| Market share | Public market-share reporting | Manually entered (see *Limitations*) |

---

## Analytics Workflow

The project follows a structured **collect → clean → feature → integrate → visualize → insight** workflow:

1. Collect cloud service and infrastructure data from public sources.
2. Clean and standardize provider-specific datasets (dedupe, handle missing values, normalize names, align regions).
3. Create summary tables and analytical features (AI-service identification, GPU classification, category counts, regional summaries, AI service share, pricing benchmarks).
4. Integrate datasets into a unified analytical model.
5. Develop interactive Tableau dashboards.
6. Generate insights on cloud ecosystems, AI services, GPU infrastructure, and regional deployment.

A `data_quality_report.csv` tracks row counts, duplicates, and missing-value percentages per dataset.

> **Note on numbering:** notebooks are prefixed `01–13` by logical phase (collect → analyze → clean → export) for readability. They were developed iteratively, so the numbers indicate logical grouping rather than a strict run-once pipeline — some steps read intermediate files produced by other steps (see the *Reproducibility note* under **How to Run**).

---

## Notebooks (`notebooks/`)

| Notebook | Purpose |
|---|---|
| `01_infrastructure_dataset.ipynb` | Collect AWS / Azure / GCP global-infrastructure data and merge into a unified dataset |
| `02_service_catalog.ipynb` | Build native service catalogs, auto-classify categories, merge all three providers |
| `03_pricing_data.ipynb` | Normalize VM / accelerator pricing across providers |
| `04_global_regions_analysis.ipynb` | Analyze region-level coverage per provider |
| `05_global_locations_analysis.ipynb` | Analyze location coverage by country / continent |
| `06_gpu_availability_analysis.ipynb` | Compare AWS & GCP GPU availability |
| `07_gpu_dataset_v2.ipynb` | Build the consolidated GPU dataset (v2) |
| `08_gpu_ai_infrastructure.ipynb` | Combine GPU + AI infrastructure signals |
| `09_ai_readiness_index.ipynb` | Derive provider-level AI service / readiness summary metrics |
| `10_market_share_analysis.ipynb` | Build the quarterly market-share trend chart |
| `11_data_cleaning.ipynb` | General cleaning & standardization step |
| `12_final_data_fixes.ipynb` | Final data corrections before export |
| `13_tableau_export.ipynb` | Export final tables for Tableau |

---

## Cleaned Data Dictionary (`cleaned_data/`)

| File | Description |
|---|---|
| `master_region_table.csv` | Consolidated region table across all providers |
| `region_summary_clean.csv` / `region_count_comparison.csv` | Region counts and comparison |
| `azure_locations_clean.csv` | Cleaned Azure location data |
| `aws_gpu_availability_clean.csv` / `aws_gpu_summary_clean.csv` | AWS GPU availability and summary |
| `azure_gpu_pricing_clean.csv` | Azure GPU pricing |
| `gcp_gpu_pricing_clean.csv` | GCP GPU pricing |
| `gpu_pricing_summary_clean.csv` | Cross-provider GPU pricing summary |
| `native_services_clean.csv` / `native_service_summary_clean.csv` | Native service catalog and summary |
| `ai_services_clean.csv` / `ai_service_summary_clean.csv` | AI services and summary |
| `market_share_clean.csv` | Quarterly market share (long format), hand-entered for the original study. Superseded by the source-cited `data/market_history/market_share.csv`; where they disagree (GCP 2024 Q4 and 2025 Q4–2026 Q1, AWS 2025 Q1) the sourced series is the one to use |
| `executive_kpi_table.csv` | Final one-row-per-provider KPI summary |
| `data_quality_report.csv` | Per-dataset quality metrics (rows, duplicates, missing %) |

---

## Dashboards & Key Findings

The report is built around three interactive Tableau dashboards:

### Dashboard 1 — Multi-Cloud Infrastructure Market Analysis
![Dashboard 1 — Infrastructure Market](images/dashboard_1_infrastructure_market.png)

Market-share trends, regional footprints, and global deployment patterns.
- **AWS** remains the market leader with the largest share and a globally diversified network.
- **Azure** has the broadest regional footprint — **57 cloud regions**.
- **GCP** is expanding through AI-focused investment and strategic regional growth.
- North America, Europe, and Asia-Pacific are the primary infrastructure hubs.

### Dashboard 2 — AI Ecosystem Analysis
![Dashboard 2 — AI Ecosystem](images/dashboard_2_ai_ecosystem.png)

AI service portfolios, capability breadth, and specialization.
- **AWS and GCP** offer the largest AI service portfolios; **Azure** is narrower on AI despite strong infrastructure.
- Foundation Models, MLOps platforms, and RAG capabilities have become core to modern AI ecosystems.

### Dashboard 3 — AI Accelerator Market Landscape
![Dashboard 3 — AI Accelerators](images/dashboard_3_ai_accelerators.png)

NVIDIA GPUs, Google TPUs, and provider-specific AI chips.
- **NVIDIA GPUs** dominate across all providers; **H100 / A100** are the most widely available.
- **GCP** differentiates with proprietary **TPUs** (v5e, v5p, v6e); **AWS** with custom silicon (**Trainium**, **Inferentia**).

### Market-share snapshot (2024 Q4 → 2026 Q3)

| Provider | Regions | AI Services | Market Share (2026 Q3) | Trend |
|---|---|---|---|---|
| **AWS**   | 34 | 6 | 26% | gradual decline (30% → 26%) |
| **Azure** | 57 | 4 | 19% | roughly stable (21% → 19%) |
| **GCP**   | 43 | 7 | 16% | fastest growth (12% → 16%) |

Market shares are Synergy Research's quarterly estimates (source URL per row in
`data/market_history/market_share.csv`).

---

## How to Run

**Requirements:** Python 3.x with:

```bash
pip install pandas numpy requests beautifulsoup4 plotly
```

The live tracker pins its own versions: `pip install -r pricing_tracker/requirements.txt`,
then `python pricing_tracker/run_all.py` (fetch + rebuild) and `python -m pytest tests`.
The pages load `docs/data/*.json`, so serve the folder instead of opening the files directly:
`python -m http.server -d docs`, then open <http://localhost:8000>.

Open the notebooks in `notebooks/` with Jupyter / VS Code and run a notebook's cells top-to-bottom. Dashboards were built in **Tableau** (`Tableau.twb`) from the exported `cleaned_data/` CSVs.

> ⚠️ **Reproducibility note:** `09_ai_readiness_index.ipynb` reads several intermediate input files (e.g. `native_cloud_service_catalog.csv`, `normalized_vm_pricing.csv`, `benchmark_pricing_summary.csv`) produced by upstream steps. If they are not present in the working directory, re-run the corresponding collection/cleaning notebooks first to regenerate them.

---

## Limitations

- **Public data only** — proprietary enterprise agreements, private pricing, and internal metrics are not reflected.
- **Snapshot in time** — the cloud market evolves rapidly; findings reflect the point of data collection.
- **Service-classification assumptions** — cross-provider categories require some subjective grouping; services may span categories.
- **List prices only** — reserved instances, savings plans, committed-use discounts and negotiated contracts are not covered.
- **Provider scope** — limited to AWS, Azure, and GCP (excludes OCI, Alibaba Cloud, IBM Cloud).
- **Manually entered market share** — cross-check against the cited source and quarter before reuse.
- Some intermediate datasets are not committed; full reproduction requires re-running upstream notebooks. See `data_quality_report.csv` for known missing-value / duplicate rates.

**Future enhancements:** additional providers (OCI, CoreWeave) · reserved and committed-use prices · price per unit of GPU throughput, not per GPU-hour.

---

## Tools

| Stage | Tools |
|---|---|
| Data collection | Public APIs, cloud catalog data, `requests` + `BeautifulSoup` |
| Data processing | Python, pandas, NumPy |
| Data storage | CSV, JSON, SQLite |
| Data visualization | Plotly (Python and Plotly.js), JavaScript dashboards, Tableau |
| Data validation | validation gates that fail the scheduled run, pytest, Microsoft Excel |
| Automation | GitHub Actions (scheduled collection, tests), GitHub Pages |
