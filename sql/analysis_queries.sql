-- Analysis queries for cloud_market.db (build it with: python sql/build_db.py).
-- Star schema: dim_provider / dim_region / dim_gpu / dim_class  x  fact_gpu_price,
-- fact_class_price, fact_general_price, fact_quarterly_financials, fact_market_share.
--
-- Prices are weekly: week_of is the Monday of the ISO week. Like the published pages, the
-- queries compare full regions only (dim_region.is_full_region), leave out the prices
-- flagged in fact_gpu_price.excluded (excluded_reason says why), and take each cloud's own
-- latest week, since a cloud whose collection failed can be a week behind the others.
-- Google's 'reserved' prices are for machines it does not sell on demand.
-- tests/test_sql.py runs every query and checks 1, 2, 4, 9 and 10 against the pages' numbers.
-- Needs SQLite 3.35+ (ln, exp).


-- 1. Like for like: each cloud's cheapest full region for every machine class this week
--    (whole machines, host VM included; ROW_NUMBER within each class and cloud)
WITH latest AS (
    SELECT r.provider_id, MAX(c.week_of) AS week_of
    FROM fact_class_price c JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
),
ranked AS (
    SELECT k.label AS machine_class, p.name AS provider, c.machine, r.region_code, r.market,
           ROUND(c.price_per_gpu, 2) AS usd_per_gpu_hour,
           ROW_NUMBER() OVER (PARTITION BY c.class_id, r.provider_id
                              ORDER BY c.price_per_gpu, r.region_code) AS rn
    FROM fact_class_price c
    JOIN dim_region r   ON r.region_id = c.region_id
    JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = c.week_of
    JOIN dim_class k    ON k.class_id = c.class_id
    JOIN dim_provider p ON p.provider_id = r.provider_id
    WHERE c.price_type = 'ondemand' AND r.is_full_region
)
SELECT machine_class, provider, machine, region_code, market, usd_per_gpu_hour
FROM ranked
WHERE rn = 1
ORDER BY machine_class, usd_per_gpu_hour;


-- 2. Chained matched-item price index per cloud and price type (the Trends page's index).
--    An item is one SKU in one region. Each week's step is the geometric-mean price change
--    of the items priced in both that week and the cloud's previous collected week, so a
--    region or SKU joining the list cannot pass for a price move. 100 = the first week.
WITH items AS (
    SELECT r.provider_id, f.price_type, f.week_of, f.region_id, f.sku,
           MIN(f.price_usd_hour) AS price
    FROM fact_gpu_price f JOIN dim_region r ON r.region_id = f.region_id
    WHERE f.price_type IN ('ondemand', 'spot') AND f.price_usd_hour > 0
      AND NOT f.excluded AND NOT f.spot_at_par
    GROUP BY r.provider_id, f.price_type, f.week_of, f.region_id, f.sku
),
weeks AS (
    SELECT provider_id, price_type, week_of,
           LAG(week_of) OVER (PARTITION BY provider_id, price_type ORDER BY week_of) AS prev_week
    FROM (SELECT DISTINCT provider_id, price_type, week_of FROM items)
),
steps AS (
    SELECT w.provider_id, w.price_type, w.week_of,
           COUNT(o.price)                                       AS matched,
           COALESCE(SUM(ABS(c.price / o.price - 1) > 1e-9), 0)  AS changed,
           EXP(AVG(LN(c.price / o.price)))                      AS relative
    FROM weeks w
    JOIN items c      ON c.provider_id = w.provider_id AND c.price_type = w.price_type
                     AND c.week_of = w.week_of
    LEFT JOIN items o ON o.provider_id = w.provider_id AND o.price_type = w.price_type
                     AND o.week_of = w.prev_week
                     AND o.region_id = c.region_id AND o.sku = c.sku
    GROUP BY w.provider_id, w.price_type, w.week_of
)
SELECT p.name AS provider, s.price_type, s.week_of, s.matched, s.changed,
       ROUND(100 * EXP(SUM(LN(COALESCE(s.relative, 1))) OVER (
           PARTITION BY s.provider_id, s.price_type ORDER BY s.week_of)), 2) AS price_index
FROM steps s JOIN dim_provider p ON p.provider_id = s.provider_id
ORDER BY provider, s.price_type, s.week_of;


-- 3. Spot discount, like for like: the same machine in the same full region and week, spot
--    against on-demand (matching machines, not SKU names, keeps Google in: its spot SKUs
--    are named differently)
WITH latest AS (
    SELECT r.provider_id, MAX(c.week_of) AS week_of
    FROM fact_class_price c JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
)
SELECT k.label AS machine_class, p.name AS provider,
       COUNT(*)                                                    AS regions,
       ROUND(100 * AVG(1 - s.price_per_gpu / o.price_per_gpu), 1)  AS avg_discount_pct,
       ROUND(100 * MIN(1 - s.price_per_gpu / o.price_per_gpu), 1)  AS min_discount_pct,
       ROUND(100 * MAX(1 - s.price_per_gpu / o.price_per_gpu), 1)  AS max_discount_pct
FROM fact_class_price o
JOIN fact_class_price s ON s.week_of = o.week_of AND s.class_id = o.class_id
                       AND s.region_id = o.region_id AND s.price_type = 'spot'
JOIN dim_region r   ON r.region_id = o.region_id
JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = o.week_of
JOIN dim_class k    ON k.class_id = o.class_id
JOIN dim_provider p ON p.provider_id = r.provider_id
WHERE o.price_type = 'ondemand' AND r.is_full_region
GROUP BY o.class_id, r.provider_id
ORDER BY machine_class, avg_discount_pct DESC;


-- 4. Where each cloud sells GPUs: full regions and machine types per continent, each
--    cloud's latest week (edge, local and government zones left out, as on the pages)
WITH latest AS (
    SELECT r.provider_id, MAX(f.week_of) AS week_of
    FROM fact_gpu_price f JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
)
SELECT r.continent, p.name AS provider,
       COUNT(DISTINCT r.region_code) AS gpu_regions,
       COUNT(DISTINCT f.sku)         AS machine_types
FROM fact_gpu_price f
JOIN dim_region r   ON r.region_id = f.region_id
JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = f.week_of
JOIN dim_provider p ON p.provider_id = r.provider_id
WHERE r.is_full_region AND NOT f.excluded
GROUP BY r.continent, p.name
ORDER BY r.continent, gpu_regions DESC;


-- 5. What location costs: for each machine class and cloud, the cheapest and the dearest
--    full region this week, and the premium of the dearest (FIRST_VALUE / LAST_VALUE over a
--    whole-partition frame)
WITH latest AS (
    SELECT r.provider_id, MAX(c.week_of) AS week_of
    FROM fact_class_price c JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
),
priced AS (
    SELECT k.label AS machine_class, p.name AS provider,
           COUNT(*)                     OVER w AS regions,
           FIRST_VALUE(r.region_code)   OVER w AS cheapest_region,
           FIRST_VALUE(c.price_per_gpu) OVER w AS cheapest,
           LAST_VALUE(r.region_code)    OVER w AS dearest_region,
           LAST_VALUE(c.price_per_gpu)  OVER w AS dearest
    FROM fact_class_price c
    JOIN dim_region r   ON r.region_id = c.region_id
    JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = c.week_of
    JOIN dim_class k    ON k.class_id = c.class_id
    JOIN dim_provider p ON p.provider_id = r.provider_id
    WHERE c.price_type = 'ondemand' AND r.is_full_region
    WINDOW w AS (PARTITION BY c.class_id, r.provider_id
                 ORDER BY c.price_per_gpu, r.region_code
                 ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
SELECT DISTINCT machine_class, provider, regions,
       cheapest_region, ROUND(cheapest, 2) AS cheapest,
       dearest_region,  ROUND(dearest, 2)  AS dearest,
       ROUND(100 * (dearest / cheapest - 1), 1) AS premium_pct
FROM priced
WHERE regions >= 2
ORDER BY premium_pct DESC;


-- 6. The three cheapest places to rent each machine class this week, across all clouds
--    (DENSE_RANK over every cloud's full regions; tied prices share a rank)
WITH latest AS (
    SELECT r.provider_id, MAX(c.week_of) AS week_of
    FROM fact_class_price c JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
),
ranked AS (
    SELECT k.label AS machine_class, p.name AS provider, r.region_code, r.market,
           ROUND(c.price_per_gpu, 2) AS usd_per_gpu_hour,
           DENSE_RANK() OVER (PARTITION BY c.class_id
                              ORDER BY ROUND(c.price_per_gpu, 4)) AS rk
    FROM fact_class_price c
    JOIN dim_region r   ON r.region_id = c.region_id
    JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = c.week_of
    JOIN dim_class k    ON k.class_id = c.class_id
    JOIN dim_provider p ON p.provider_id = r.provider_id
    WHERE c.price_type = 'ondemand' AND r.is_full_region
)
SELECT machine_class, rk, provider, region_code, market, usd_per_gpu_hour
FROM ranked
WHERE rk <= 3
ORDER BY machine_class, rk, provider, region_code;


-- 7. NVIDIA vs AMD vs custom silicon: what each cloud offers this week
WITH latest AS (
    SELECT r.provider_id, MAX(f.week_of) AS week_of
    FROM fact_gpu_price f JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
)
SELECT p.name AS provider, g.vendor,
       COUNT(DISTINCT g.model)     AS models,
       COUNT(DISTINCT f.sku)       AS machine_types,
       COUNT(DISTINCT f.region_id) AS full_regions
FROM fact_gpu_price f
JOIN dim_gpu g      ON g.gpu_id = f.gpu_id
JOIN dim_region r   ON r.region_id = f.region_id
JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = f.week_of
JOIN dim_provider p ON p.provider_id = r.provider_id
WHERE r.is_full_region AND NOT f.excluded
GROUP BY p.name, g.vendor
ORDER BY provider, machine_types DESC;


-- 8. Cloud revenue growth year on year and operating margin (LAG over four quarters).
--    Azure is Microsoft's Intelligent Cloud segment, reported through 2026Q2.
SELECT f.quarter, p.name AS provider, f.revenue_musd,
       ROUND(100.0 * (f.revenue_musd * 1.0 / LAG(f.revenue_musd, 4) OVER (
           PARTITION BY p.name ORDER BY f.quarter) - 1), 1) AS yoy_growth_pct,
       ROUND(100.0 * f.operating_income_musd / f.revenue_musd, 1) AS op_margin_pct
FROM fact_quarterly_financials f
JOIN dim_provider p ON p.provider_id = f.provider_id
ORDER BY provider, f.quarter;


-- 9. Serving 5 TB a month to the internet from each full region, at list price with the
--    volume tiers applied (LEAD finds where each tier ends) and AWS's 100 GB monthly
--    allowance deducted: the egress column of the Cloud costs page
WITH latest AS (
    SELECT r.provider_id, MAX(g.week_of) AS week_of
    FROM fact_general_price g JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
),
allowance(provider, free_gb) AS (VALUES ('AWS', 100.0)),
tiers AS (
    SELECT p.name AS provider, r.region_code, r.market, r.continent, g.price_usd,
           MAX(g.tier_start, COALESCE(a.free_gb, 0)) AS charged_from,
           LEAD(g.tier_start) OVER (PARTITION BY g.region_id ORDER BY g.tier_start) AS tier_end
    FROM fact_general_price g
    JOIN dim_region r   ON r.region_id = g.region_id
    JOIN latest l       ON l.provider_id = r.provider_id AND l.week_of = g.week_of
    JOIN dim_provider p ON p.provider_id = r.provider_id
    LEFT JOIN allowance a ON a.provider = p.name
    WHERE g.product = 'egress' AND r.is_full_region
)
SELECT provider, region_code, market, continent,
       ROUND(SUM(price_usd * MAX(0, MIN(5000, COALESCE(tier_end, 5000)) - charged_from)), 2)
           AS usd_per_month,
       ROUND(SUM(price_usd * MAX(0, MIN(5000, COALESCE(tier_end, 5000)) - charged_from))
             / 5000, 4) AS usd_per_gb
FROM tiers
GROUP BY provider, region_code, market, continent
ORDER BY provider, usd_per_month;


-- 10. A general-purpose 4 vCPU / 16 GiB VM for a month (730 hours) in every market all
--     three clouds serve, at each cloud's cheapest full region there. Google sells no fixed
--     n2-standard-4 price, so it is built from the region's N2 rates: 4 vCPUs + 16 GiB.
WITH latest AS (
    SELECT r.provider_id, MAX(g.week_of) AS week_of
    FROM fact_general_price g JOIN dim_region r USING (region_id)
    GROUP BY r.provider_id
),
general AS (
    SELECT g.* FROM fact_general_price g
    JOIN dim_region r ON r.region_id = g.region_id
    JOIN latest l     ON l.provider_id = r.provider_id AND l.week_of = g.week_of
    WHERE g.price_type = 'ondemand'
),
vm AS (
    SELECT region_id, price_usd AS usd_per_hour FROM general WHERE product = 'vm'
    UNION ALL
    SELECT cpu.region_id, 4 * cpu.price_usd + 16 * ram.price_usd
    FROM general cpu
    JOIN general ram ON ram.region_id = cpu.region_id AND ram.product = 'host_ram'
                    AND ram.sku = 'N2'
    WHERE cpu.product = 'host_cpu' AND cpu.sku = 'N2'
)
SELECT r.market,
       ROUND(730 * MIN(CASE WHEN p.name = 'AWS'   THEN vm.usd_per_hour END), 2) AS aws_usd,
       ROUND(730 * MIN(CASE WHEN p.name = 'Azure' THEN vm.usd_per_hour END), 2) AS azure_usd,
       ROUND(730 * MIN(CASE WHEN p.name = 'GCP'   THEN vm.usd_per_hour END), 2) AS google_usd
FROM vm
JOIN dim_region r   ON r.region_id = vm.region_id
JOIN dim_provider p ON p.provider_id = r.provider_id
WHERE r.is_full_region AND r.market IS NOT NULL
GROUP BY r.market
HAVING COUNT(DISTINCT p.name) = 3
ORDER BY aws_usd;
