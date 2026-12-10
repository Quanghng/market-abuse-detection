# Power BI build guide

The `.pbix` file is not in the repo (it is built by hand in Power BI Desktop). This guide gives the data model, the DAX measures and the pages to build from the files in `data/output/`. Run `python -m src.run_rules`, `python -m src.evaluate` and `python -m src.export_powerbi` first.

**Alert statuses are simulated.** The rules only write `open`. In the export, alerts from the days before the newest one are marked `escalated` (the alert hits a planted case) or `closed` (it does not) by a script that reads the planted answers; the newest day stays `open`. This stands in for an analyst and must not be presented as real review. Every alert row carries `review_source` saying so. Set `export.simulated_review: false` in `config.yaml` to keep everything `open`.

## 1. Load the data

*Get data → Text/CSV* (or *Parquet*), one query per file in `data/output/`:

| Table | Grain | Use |
|---|---|---|
| `alerts` | one alert | main fact table |
| `alert_evidence` | one order or trade side behind an alert | drill-through, price timeline marks |
| `prices` | symbol × minute | price line |
| `events` | one fictional announcement | vertical markers |
| `accounts` | one account | account details |
| `dim_date`, `dim_symbol`, `dim_rule` | dimensions | slicers |
| `kpi_daily`, `kpi_weekly` | day × rule, week × rule | reporting tables |
| `metrics` | split × rule | precision / recall / F1 |
| `threshold_sweeps` | rule × parameter value | tuning curves |

Check the types: `date` / `week_start` = Date; `ts`, `ts_start`, `ts_end`, `minute_ts` = Date/Time; scores and prices = Decimal.

## 2. Relationships (single direction, one-to-many)

| One side | Many side |
|---|---|
| `dim_date[date]` | `alerts[date]`, `events[date]`, `kpi_daily[date]` |
| `dim_rule[rule]` | `alerts[rule]`, `kpi_daily[rule]`, `kpi_weekly[rule]`, `metrics[rule]`, `threshold_sweeps[rule]` |
| `dim_symbol[symbol]` | `alerts[symbol]`, `prices[symbol]`, `events[symbol]`, `alert_evidence[symbol]` |
| `alerts[alert_id]` | `alert_evidence[alert_id]` |
| `accounts[account_id]` | `alerts[account_id]` |

`prices` is joined to `alert_evidence` only through the symbol and time in visuals, so do not add a relationship between them. `kpi_weekly[week_start]` can be joined to `dim_date[week_start]` only if you make `week_start` unique in a separate week table. The simplest option is to use it on its own, without a relationship.

## 3. DAX measures

Create a table `_Measures` (Enter data, one empty column) and put these in it.

```DAX
Alerts Raised = COUNTROWS ( alerts )

Alerts Escalated = CALCULATE ( [Alerts Raised], alerts[status] = "escalated" )
Alerts Closed    = CALCULATE ( [Alerts Raised], alerts[status] = "closed" )
Alerts Open      = CALCULATE ( [Alerts Raised], alerts[status] = "open" )

Alerts Reviewed = [Alerts Escalated] + [Alerts Closed]

Escalation Rate = DIVIDE ( [Alerts Escalated], [Alerts Reviewed] )

-- Precision and recall come from evaluate.py, per split. Use a split slicer (tune / test).
Precision = SUM ( metrics[true_alerts] ) / SUM ( metrics[alerts] )
Recall    = SUM ( metrics[cases_found] ) / SUM ( metrics[cases] )
F1        = DIVIDE ( 2 * [Precision] * [Recall], [Precision] + [Recall] )

-- Week-over-week change of alerts raised, from the weekly KPI table
Weekly Alerts = SUM ( kpi_weekly[raised] )
Previous Week Alerts =
    VAR current_week = MAX ( kpi_weekly[week_start] )
    RETURN CALCULATE ( [Weekly Alerts], kpi_weekly[week_start] = current_week - 7, ALL ( kpi_weekly[week_start] ) )
WoW Change % = DIVIDE ( [Weekly Alerts] - [Previous Week Alerts], [Previous Week Alerts] )
```

Notes:
- The data covers a single week (2026-11-30 to 2026-12-04), so `WoW Change %` is blank here. It is there for when more weeks are generated.
- `Precision` and `Recall` sum counts before dividing, so they are correct when several rules are selected. Never average the per-rule ratios.
- Always put a `metrics[split]` slicer on the page and say which split is shown. Thresholds were tuned on `tune`; report `test`.

## 4. Pages

1. **Overview**
   - Cards: `Alerts Raised`, `Alerts Open`, `Alerts Escalated`, `Escalation Rate`.
   - Clustered column: `dim_date[date]` on the axis, `Alerts Raised` as values, `dim_rule[rule_name]` as legend.
   - Bar charts: `Alerts Raised` by `alerts[symbol]` and by `alerts[account_id]` (top 10).
   - Stacked bar: `Alerts Raised` by `dim_rule[rule_name]`, legend `alerts[status]`.
   - Slicers: `dim_date[date]`, `dim_rule[rule_name]`.
2. **Alert review**
   - Table of `alerts` (alert_id, rule, account, symbol, ts_start, ts_end, score, status), sorted by `score` descending.
   - Line chart `prices[minute ts]` × `prices[close]`, filtered to the symbol of the selected alert (the symbol relationship does this). Add the `events` table as a second series or a reference line.
   - Table of `alert_evidence` for the selected alert (entity type, time, side, qty, price).
   - Set a drill-through on `alert_id` if you want a separate page.
3. **Rule performance**
   - Table from `metrics`: rule, alerts, true_alerts, cases, cases_found, precision, recall, f1, with the `split` slicer.
   - Line chart from `threshold_sweeps`: `value` on the axis, `precision`, `recall` as lines, one chart per rule (filter by `rule`, `param`).
   - Mark the configured threshold with a text box; the numbers come from `config.yaml`.
4. **Reporting**
   - Matrix from `kpi_daily`: rows `date`, columns `rule`, values `raised`, `escalated`, `closed`, `open`.
   - Matrix from `kpi_weekly` with the same values, plus `WoW Change %`.

## 5. Check before you present

- `Alerts Raised` over all data = number of rows in `alerts.csv` (222 on seed 42, default config).
- `Alerts Open + Escalated + Closed = Alerts Raised`.
- State on the report that statuses are simulated and that all figures come from a synthetic desk.
