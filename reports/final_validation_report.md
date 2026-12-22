# Final Validation Report

## Completed checks
- Re-ran `python build_project.py` successfully against the original raw datasets.
- Confirmed 340,249 raw order rows; 1,133 exact copies and 2,569 verified mirrored rows removed (3,702 total).
- Confirmed 336,547 unique transaction rows after deduplication.
- Confirmed 316,981 delivered non-test orders across the full period and 173,726 since launch.
- Confirmed 29,343 night orders since launch (16.89%).
- Confirmed four canonical cities and 102,224 raw UTC-stamped legacy POS rows.
- Confirmed 10,005 deduplicated refund transactions and 0 unmatched refund parent IDs.
- Confirmed all 12 business-question answers were generated.
- All four notebooks are valid; dashboard Python syntax compiles; three Excel workbooks were generated.

## Not runtime-tested in this environment
- DuckDB is not installed, so SQL was authored but not executed here.
- Streamlit is not installed, so the dashboard was syntax-checked but not launched in a browser.

Install dependencies locally using `pip install -r requirements.txt`, then run the SQL in DuckDB and launch `streamlit run dashboard/app.py`.
