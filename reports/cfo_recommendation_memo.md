# CFO Decision Memo — Zippto Night Owl

**Decision:** Do not continue a blanket midnight–4:00 AM service in its current form. Move to a tightly targeted, city/store-level pilot with explicit contribution guardrails.

## Evidence
1. Night orders represent **16.89%** of delivered orders since launch, with night AOV of **INR475.08** versus **INR575.30** during the day.
2. After goods gross margin, delivery fees, hourly rider cost, packaging and allocated store-night costs, night contribution is **INR-25.62 per order**, compared with **INR94.88** for day orders.
3. **Hyderabad** is the weakest city on night contribution at **INR-56.49 per night order**. Free-delivery treatment generated 14.85% lift in night orders per assigned user (treatment 0.7467; control 0.6501). Treatment increased orders per assigned user by 0.0966 (95% CI +0.0670 to +0.1262; p<0.001), but conversion was not significant (p=0.377) and conditional AOV was not significant (p=0.707). Contribution per assigned user was worse under free delivery (INR-27.64 vs INR-8.06; difference INR-19.57, 95% CI INR-20.96 to INR-18.19; p<0.001), so the frequency lift did not improve unit economics.

## Recommendation
Keep the service only where store-level economics can be improved: reduce idle-store coverage, concentrate operations into high-density store-night clusters, and test delivery-fee/threshold alternatives. Pause or redesign persistently negative city/store-night cohorts rather than applying one city-wide decision.

## Risks and controls
- Fixed store-night costs remain payable even on zero-order store-nights; each city's full 57-night enabled-store cost pool is allocated across that city's night orders.
- Refunds and promotions reduce realized goods margin; monitor net revenue, not GMV alone.
- Experiment effects may vary by week; inspect `experiment_weekly_novelty.csv` for persistence.
- City-level average economics can hide store-level winners and losers.

**Source:** Cleaned transaction records and supplied cost assumptions. All amounts are INR.
