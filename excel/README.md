# Trade reconciliation in Excel (VBA)

A bank books every trade twice: the **front office** (the trading desk) and the **back office** (settlement). Both records should agree. Reconciliation matches them and lists the differences ("breaks") so someone can fix them before settlement.

`Reconcile.bas` does this in Excel. `src/reconcile.py` does the same match in Python and is the tested reference; the VBA was written to give the same break list but has not been run by the pipeline.

## Break types

| Break | Meaning |
|---|---|
| `missing_in_back_office` | trade is in the front-office file only |
| `missing_in_front_office` | trade is in the back-office file only |
| `duplicate_in_back_office` | trade booked more than once in the back office (`back_office` = number of bookings) |
| `qty_mismatch` | quantities differ |
| `price_mismatch` | prices differ by more than 0.0001 (`recon.price_tolerance`) |

## Steps

1. Build the files: `python -m src.make_recon_files` (needs the DuckDB from `make data`). This writes `data/output/recon/front_office_trades.csv`, `back_office_trades.csv` and `planted_breaks.csv` (the breaks planted on purpose, from `recon:` in `config.yaml`).
2. Optional, for comparison: `python -m src.reconcile` writes the Python break list to `data/output/recon/breaks.csv`.
3. In Excel: `Alt+F11` opens the VBA editor → **File → Import File…** → pick `excel/Reconcile.bas`.
4. Close the editor, `Alt+F8` → run `ReconcileTrades`. Pick the front-office file, then the back-office file.
5. A new workbook opens with a `Breaks` sheet (trade_id, break_type, front_office, back_office), sorted like `breaks.csv`, and a message with the number of breaks.

To keep the macro, save the workbook as `.xlsm` (macro-enabled) or import the module into your Personal Macro Workbook.

## Checking the VBA against Python

Open `breaks.csv` next to the `Breaks` sheet: they should have the same rows. With the default config both list 32 breaks, 8 of each planted type. The files must keep the column order `trade_id,ts,symbol,qty,price`.
