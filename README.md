# Garden Crew Insights (demo)

Sales, stock and demand planning for a UAE plant nursery, built with Python and Streamlit.

> **This is a public demo with made-up data.** The plant list, prices, customers, quantities and
> stock are all invented. The client's real data is never included.

## What it does

- **Combines two sales sources into one view.** Invoices come from the Zoho Books API. Point-of-sale
  data comes from monthly Vyapar Excel exports. Both are normalised into one SQLite model.
- **Matches the same plant across systems.** Names differ between the two systems
  (`Peace Lilly 17 cm` vs `Spathiphyllum 17cm`). Fuzzy matching proposes pairs, a person confirms
  them, and different pot sizes are never merged.
- **Categories.** Imported, Nursery and Trading, taken from each system's own settings.
- **Stock health.** Low cover, slow movers (no sale in 90 days) and overstock.
- **Forecast and production.** Monthly demand per plant, turned into how many to start growing
  now, using each plant's grow time and expected losses.
- **Monthly report.** One click to PDF and Excel.

## Run it

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\streamlit run app.py
```

The app builds `data/demo.db` from `gardencrew/sample.py` if it isn't there.

## Tech

Python · pandas · SQLite · Streamlit · Plotly · statsmodels · RapidFuzz · REST API (Zoho Books) · openpyxl · fpdf2
