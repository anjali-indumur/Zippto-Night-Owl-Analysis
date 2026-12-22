# M1 Data Quality and Cleaning Report

## Scope
Original raw files are retained unchanged in `data/`. Analysis uses delivered, non-test orders.

## Findings
- Raw order rows: 340,249.
- Exact duplicate rows removed: 1,133.
- Additional mirrored rows removed: 2,569. Each repeated order ID was compared on customer/store/rider/status/financial/fulfilment fields and normalized instant; all matched.
- Unique transaction rows after deduplication: 336,547.
- Delivered non-test orders: 316,981.
- Refund transactions: 10,005; unmatched parent IDs: 0.
- Raw UTC-stamped legacy POS rows: 102,224; these were converted to IST. App timestamps were treated as already IST.
- City spellings standardized to four canonical cities: Bengaluru, Mumbai, Gurugram and Hyderabad.
- Cancelled and test records are retained in the transaction audit but excluded from delivered business metrics. Refunds are not counted as orders; their negative GMV is linked to the parent delivered order using the `-R` suffix.

## Important caveats
No missing values were imputed. Refund matching is based on the source convention that refund IDs append `-R` to the original order ID. Conflicting repeated IDs cause the build to stop rather than silently discard data.
