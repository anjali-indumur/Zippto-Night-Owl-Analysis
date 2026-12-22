# AI Judgment Log

| Decision / task | AI-assisted proposal | Validation performed | Outcome |
|---|---|---|---|
| Duplicate handling | Remove exact and repeated-ID records | Compared repeated IDs across business fields and normalized UTC instants | Removed 1,133 exact copies and 2,569 verified mirrored rows; abort on conflicts |
| City normalization | Map 13 observed spellings to four canonical cities | Compared raw unique values and dimension city labels | Applied explicit mapping in build script |
| Time zones | Treat legacy POS timestamps as UTC and app timestamps as IST | Compared mirrored rows after conversion; verified identical instants | Converted legacy POS to IST; app left unchanged |
| Refund matching | Link `-R` refund IDs to parent order IDs | Checked unmatched parent keys and aggregated negative GMV | 0 unmatched parents |
| Test/cancelled handling | Exclude from delivered business metrics | Counted flags/status after deduplication | Retained in audit; excluded from delivered output |
| Fixed night cost | Allocate enabled-store cost including zero-order stores | Included all enabled store-nights, including zero-order nights | Allocated each city's full 57-night fixed-cost pool across that city's night orders |
| Experiment | Use assigned users as denominator | Built zero-filled customer-level outcomes; Welch tests and CIs | Intent-to-treat summaries and tests produced |

## Limitations
The experiment analysis is observational at customer level after assignment, and standard errors use Welch tests on customer-level outcomes. AOV among purchasers is conditional and should not be interpreted as an unbiased causal effect. Weekly novelty is descriptive.
