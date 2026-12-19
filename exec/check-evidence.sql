-- Run task check:evidence after data:delete-cancelled. Recompute March totals
-- from Iceberg and MiniPG independently of the local rollup so a stale
-- station_sla_summary cannot pass by agreeing with itself.

-- Use the hand-labeled verdicts rather than repeating the classifier's decision rule.
CREATE TEMP TABLE hand_doc AS
SELECT content::JSON AS doc
FROM read_text('config/hand-labels.json');

CREATE TEMP TABLE hand_policy AS
SELECT (doc->'policy'->>'yes_above')::DOUBLE AS yes_above
FROM hand_doc;

CREATE TEMP TABLE hand_answers AS
SELECT
    (j.value->>'note_id')::INTEGER AS note_id,
    j.value->>'label' AS label,
    j.value->>'expected' AS expected
FROM hand_doc, json_each(json_extract(doc, '$.labels')) j;

-- 1. Count departures for each station and month with a target.
CREATE TEMP TABLE station_departures AS
SELECT
    st.station_code,
    st.station_name,
    t.target_month,
    count(*) AS departure_count,
    count(*) FILTER (WHERE s.is_cancelled) AS cancelled_count
FROM uc.default.services s
JOIN uc.default.stations st USING (station_code)
JOIN pg.station_targets t
  ON t.station_code = s.station_code
 AND t.target_month = date_trunc('month', s.service_date)::DATE
GROUP BY st.station_code, st.station_name, t.target_month;

-- 2. A keyword also matches a cancelled plan and a closure at another station.
CREATE TEMP TABLE closure_check AS
SELECT
    n.note_id,
    st.station_code,
    st.station_name,
    regexp_matches(n.body, '(?i)\bclos(ed|ure|e)\b') AS keyword_hit,
    (l.note_id IS NOT NULL) AS confirmed_closure,
    l.probability
FROM pg.station_notes n
JOIN uc.default.stations st USING (station_code)
LEFT JOIN pg.note_labels l ON l.note_id = n.note_id AND l.label = 'track_closure';

-- 3. Multi-label preservation check (note 4 at ASD has both severe_weather and staffing_shortage).
CREATE TEMP TABLE overlapping_notes AS
SELECT
    note_id,
    list(DISTINCT label ORDER BY label) AS labels
FROM pg.note_labels
GROUP BY note_id
HAVING count(DISTINCT label) >= 2;

-- 4. Group labels by station before joining. Otherwise the two labels on
-- note 4 would produce two summary rows for Amsterdam.
CREATE TEMP TABLE sla_variance AS
WITH station_labels AS (
    SELECT
        n.station_code,
        list(DISTINCT l.label ORDER BY l.label) AS labels
    FROM pg.station_notes n
    JOIN pg.note_labels l USING (note_id)
    GROUP BY n.station_code
)
SELECT
    st.station_code,
    st.station_name,
    t.target_month,
    coalesce(sd.departure_count, 0) AS actual_departures,
    t.target_departures,
    coalesce(sd.departure_count, 0) - t.target_departures AS delta,
    CASE
        WHEN coalesce(sd.departure_count, 0) < t.target_departures THEN 'missed'
        WHEN coalesce(sd.departure_count, 0) > t.target_departures THEN 'exceeded'
        ELSE 'met'
    END AS sla_status,
    coalesce(sl.labels, []) AS affirmative_labels
FROM pg.station_targets t
JOIN uc.default.stations st USING (station_code)
LEFT JOIN station_departures sd USING (station_code, station_name, target_month)
LEFT JOIN station_labels sl USING (station_code)
ORDER BY t.target_departures DESC, st.station_code;

-- 5. The verdict explains why departures cannot establish who worked from home.
-- The assertion below checks note 6's station and absence of published labels.
CREATE TEMP TABLE claim_checks AS
SELECT
    n.note_id,
    st.station_code,
    st.station_name,
    n.noted_on,
    'not_directly_testable'::VARCHAR AS claim_verdict,
    'services logs train departures and delays, not commuter headcounts or remote-work rates'::VARCHAR AS reason
FROM pg.station_notes n
JOIN uc.default.stations st USING (station_code)
WHERE n.note_id = 6;

-- A missing row can make a scalar comparison NULL. IS NOT TRUE catches
-- that case as well as false. DuckDB's -bail stops at the first error.
CREATE TEMP MACRO assert_true(cond, msg) AS
    CASE WHEN cond IS NOT TRUE THEN error(msg) END;

SELECT assert_true(
    (SELECT count(*) FROM uc.default.stations) = 578,
    'Expected 578 stations in uc.default.stations'
);

SELECT assert_true(
    (SELECT count(*) FROM uc.default.tariffs) = 158802,
    'Expected 158802 rows in restricted table uc.default.tariffs'
);

SELECT assert_true(
    (SELECT count(*) FROM pg.station_targets) = 5,
    'Expected 5 targets in pg.station_targets'
);

SELECT assert_true(
    (SELECT count(*) FROM pg.station_notes) = 6,
    'Expected 6 canonical notes in pg.station_notes'
);

SELECT assert_true(
    (SELECT count(*) FROM uc.default.services) = 1601338
    AND (SELECT count(*) FILTER (WHERE is_cancelled) FROM uc.default.services) = 0,
    'Expected 1601338 valid departures and 0 cancelled rows after DELETE'
);

-- Check the final Amsterdam total after cancellation removal.
SELECT assert_true(
    (SELECT actual_departures FROM sla_variance WHERE station_code = 'ASD') = 20456
    AND (SELECT delta FROM sla_variance WHERE station_code = 'ASD') = -544,
    'Grain-safe variance failed for ASD (expected 20456 departures, delta -544)'
);

SELECT assert_true(
    (SELECT list(station_code ORDER BY station_code) FROM sla_variance WHERE sla_status = 'missed')
    = ['ASD', 'RTD', 'UT'],
    'Expected missed stations [ASD, RTD, UT]'
);

SELECT assert_true(
    (SELECT list(note_id ORDER BY note_id) FROM closure_check WHERE keyword_hit) = [1, 2, 3]
    AND (SELECT list(note_id ORDER BY note_id) FROM closure_check WHERE confirmed_closure) = [1],
    'False-positive filtering check failed: expected keyword hits [1, 2, 3] and published track_closure on note 1 only'
);

SELECT assert_true(
    (SELECT count(*) FROM overlapping_notes) = 1
    AND (SELECT labels FROM overlapping_notes WHERE note_id = 4) = ['severe_weather', 'staffing_shortage'],
    'Multi-label preservation check failed for note 4'
);

-- Verify pg.note_labels against config/hand-labels.json expectations:
-- every expected 'yes' row must be published, zero expected 'no' (or unknown) rows may appear,
-- expected 'unsettled' rows (note 5) may be absent or published by a live run, and every published
-- row must exceed policy.yes_above.
SELECT assert_true(
    NOT EXISTS (
        SELECT 1
        FROM hand_answers a
        LEFT JOIN pg.note_labels l USING (note_id, label)
        WHERE a.expected = 'yes' AND l.note_id IS NULL
    )
    AND NOT EXISTS (
        SELECT 1
        FROM pg.note_labels l
        LEFT JOIN hand_answers a USING (note_id, label)
        WHERE a.expected IS NULL OR a.expected = 'no'
    )
    AND (SELECT min(probability) FROM pg.note_labels) > (SELECT yes_above FROM hand_policy),
    'pg.note_labels violated expected affirmative/negative label contract'
);

SELECT assert_true(
    (SELECT list(station_code) FROM claim_checks) = ['RTD']
    AND NOT EXISTS (SELECT 1 FROM pg.note_labels WHERE note_id = 6),
    'Expected note 6 at RTD with zero published labels'
);

-- Five joined rows alone would let a duplicate station replace a missing one.
SELECT assert_true(
    (SELECT count(*) FROM contextbase.main.station_sla_summary) = 5
    AND (SELECT count(*) FROM sla_variance) = 5
    AND (
        SELECT count(DISTINCT (r.station_code, r.target_month))
        FROM contextbase.main.station_sla_summary r
        JOIN sla_variance v USING (station_code, target_month)
        WHERE r.actual_departures = v.actual_departures
          AND r.target_departures = v.target_departures
          AND r.delta = v.delta
          AND r.sla_status = v.sla_status
    ) = 5,
    'Local DuckDB rollup contextbase.main.station_sla_summary is out of sync with uc.default.services'
);

SELECT * FROM sla_variance;
SELECT 'ALL_EVIDENCE_CHECKS_PASSED' AS check_status,
       (SELECT count(*) FILTER (WHERE keyword_hit) FROM closure_check) AS keyword_hits,
       (SELECT count(*) FILTER (WHERE confirmed_closure) FROM closure_check) AS confirmed_closures,
       (SELECT count(*) FROM overlapping_notes) AS multi_label_notes,
       (SELECT count(*) FROM claim_checks) AS untestable_claims,
       (SELECT count(*) FROM sla_variance WHERE sla_status = 'missed') AS missed_stations;
