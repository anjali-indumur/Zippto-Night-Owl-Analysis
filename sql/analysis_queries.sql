-- Run from the project root in DuckDB.
CREATE OR REPLACE VIEW raw_orders AS SELECT * FROM read_csv_auto('data/orders.csv', header=true);
CREATE OR REPLACE VIEW delivered_orders AS SELECT * FROM read_csv_auto('outputs/delivered_orders_all_clean.csv', header=true);
CREATE OR REPLACE VIEW since_launch AS SELECT * FROM read_csv_auto('outputs/delivered_orders_since_launch_clean.csv', header=true);
CREATE OR REPLACE VIEW deduplicated_transactions AS SELECT * FROM read_csv_auto('outputs/transactions_deduplicated_audit.csv', header=true);
CREATE OR REPLACE VIEW experiment_assignment AS SELECT * FROM read_csv_auto('data/experiment_assignment.csv', header=true);

-- Q1: delivered orders after cleaning (all 16 weeks)
SELECT COUNT(*) AS delivered_orders FROM delivered_orders;

-- Q2: net GMV by city since launch, ranked
SELECT city, SUM(net_gmv) AS net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC;

-- Q3: share of orders since launch that are night orders
SELECT 100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*) AS night_share_pct FROM since_launch;

-- Q4: AOV of night and day orders
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, AVG(gmv) AS aov FROM since_launch GROUP BY 1;

-- Q5: on-time percentage for night and day orders
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, 100.0 * AVG(CAST(on_time AS INTEGER)) AS on_time_pct FROM since_launch GROUP BY 1;

-- Q6: contribution margin per order for night and day
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, AVG(contribution) AS contribution_per_order FROM since_launch GROUP BY 1;

-- Q7: city with the most negative contribution per night order
SELECT
    city,
    AVG(contribution) AS contribution_per_night_order,
    COUNT(*) AS night_orders
FROM since_launch
WHERE is_night
GROUP BY city
ORDER BY contribution_per_night_order ASC
LIMIT 1;

-- Q8: night repeat rate among customers with at least one night order
WITH customer_nights AS (SELECT customer_id, COUNT(*) AS night_orders FROM since_launch WHERE is_night GROUP BY customer_id)
SELECT 100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*) AS repeat_rate_pct FROM customer_nights;

-- Q9: refunded GMV as a percentage of GMV, night vs day
SELECT CASE WHEN is_night THEN 'night' ELSE 'day' END AS period, 100.0 * SUM(refund_gmv) / SUM(gmv) AS refund_rate_pct FROM since_launch GROUP BY 1;

-- Q10: duplicate rows removed (raw rows minus unique transaction IDs after cleaning)
SELECT (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM deduplicated_transactions) AS duplicate_rows_removed;

-- Q11: raw rows stamped in UTC (legacy POS source)
SELECT COUNT(*) AS utc_stamped_rows FROM raw_orders WHERE source_system = 'legacy_pos';

-- Q12: night orders per assigned user and percentage lift
WITH night_counts AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders
    FROM since_launch
    WHERE is_night
    GROUP BY customer_id
),
group_summary AS (
    SELECT
        a.experiment_group,
        COUNT(*) AS assigned_users,
        SUM(COALESCE(n.night_orders, 0)) AS night_orders,
        SUM(COALESCE(n.night_orders, 0)) * 1.0
            / COUNT(*) AS orders_per_user
    FROM experiment_assignment a
    LEFT JOIN night_counts n USING (customer_id)
    GROUP BY a.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    orders_per_user,
    100.0 * (
        MAX(CASE WHEN experiment_group = 'free_delivery'
            THEN orders_per_user END) OVER ()
        /
        MAX(CASE WHEN experiment_group = 'control'
            THEN orders_per_user END) OVER ()
        - 1
    ) AS lift_pct
FROM group_summary
ORDER BY experiment_group;
