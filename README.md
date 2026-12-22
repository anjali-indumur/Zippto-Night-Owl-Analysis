## Live Dashboard

Explore the interactive Zippto Night Owl CFO Decision Dashboard:

[Open Streamlit Dashboard](https://zippto-night-owl-analysisgit-pvrsfvnjb4rzv4jtwqs3sk.streamlit.app/)
# Zippto Night Owl Analysis

End-to-end project built from the supplied v1.1 source files.

## Results snapshot
- Clean delivered non-test orders: 316,981
- Night share since launch: 16.89%
- Night contribution/order: INR-25.62
- Day contribution/order: INR94.88

## Run
1. Create/activate a Python environment.
2. Install: `pip install -r requirements.txt` (root requirements file).
3. Run: `python build_project.py`.
4. Dashboard: `streamlit run dashboard/app.py`.

## Structure
- `data/`: original, unchanged source datasets.
- `outputs/`: cleaned data and analysis tables.
- `excel/`: formatted audit and analysis workbooks.
- `notebooks/`: beginner-friendly analysis notebooks.
- `sql/`: DuckDB-compatible business-question SQL guide.
- `dashboard/`: Streamlit + Plotly dashboard.
- `reports/`: data-quality report, CFO memo and AI judgment log.

## Definitions
Night = 00:00–03:59 IST. Since launch = 28 Sep 2026 onward. Delivered, non-test orders only. Legacy POS timestamps are UTC; app timestamps are IST. Refund IDs append `-R` and are linked to parent orders.
