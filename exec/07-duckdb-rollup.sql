-- Design: rebuild a local table so Auto Ontology can read the summary without
-- attaching Iceberg or MiniPG. Earlier OpenIVM tests reported a successful
-- refresh but missed new Iceberg rows. See README.md for the extension limits.
-- Checklist: check column changes against scripts/compare.py and exec/check-evidence.sql.
-- A table rename also affects the count query in exec/ao-read-check.py.

CREATE OR REPLACE TABLE contextbase.main.station_sla_summary AS
WITH station_counts AS (
    SELECT
        s.station_code,
        t.target_month,
        -- Actuals include cancelled departures until data:delete-cancelled
        -- removes them. Filtering here would hide the change in SLA status.
        count(*) AS departure_count,
        count(*) FILTER (WHERE NOT s.is_cancelled) AS valid_departures,
        count(*) FILTER (WHERE s.is_cancelled) AS cancelled_departures,
        round(avg(s.departure_delay_min) FILTER (WHERE NOT s.is_cancelled), 2) AS avg_delay_min
    FROM uc.default.services s
    JOIN pg.station_targets t
      ON t.station_code = s.station_code
     AND t.target_month = date_trunc('month', s.service_date)::DATE
    GROUP BY s.station_code, t.target_month
)
SELECT
    st.station_code,
    st.station_name,
    st.station_type,
    t.target_month,
    coalesce(c.departure_count, 0) AS actual_departures,
    coalesce(c.valid_departures, 0) AS valid_departures,
    coalesce(c.cancelled_departures, 0) AS cancelled_departures,
    t.target_departures,
    actual_departures - t.target_departures AS delta,
    CASE
        WHEN delta < 0 THEN 'missed'
        WHEN delta > 0 THEN 'exceeded'
        ELSE 'met'
    END AS sla_status,
    coalesce(c.avg_delay_min, 0.0) AS avg_delay_min
FROM pg.station_targets t
JOIN uc.default.stations st USING (station_code)
LEFT JOIN station_counts c USING (station_code, target_month)
ORDER BY t.target_departures DESC, st.station_code;

-- Write the refresh into the database file before Auto Ontology opens it read-only.
CHECKPOINT;
