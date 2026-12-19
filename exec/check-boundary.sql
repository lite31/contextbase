-- Replay the two recorded query shapes. Only the fictional Amsterdam closure varies.
CREATE TEMP TABLE cases AS
SELECT * FROM (VALUES (0.69, false), (0.70, false), (0.71, true)) AS c(score, expected);

CREATE TEMP TABLE labels AS
SELECT score, station_code, label, probability
FROM cases CROSS JOIN (VALUES
    ('ASD', 'severe_weather', 0.95),
    ('ASD', 'staffing_shortage', 0.93),
    ('UT', 'track_closure', 0.96)
) AS n(station_code, label, probability)
UNION ALL SELECT score, 'ASD', 'track_closure', score FROM cases;

CREATE TEMP TABLE reports AS
WITH stations AS (
    SELECT * FROM 'config/march-summary.csv' CROSS JOIN cases
), revised AS (
    SELECT station_code, score, list(label ORDER BY label) AS included
    FROM labels WHERE probability > 0.70
    GROUP BY station_code, score
)
SELECT s.*,
       (SELECT list(label ORDER BY label) FROM labels n
        WHERE n.station_code = s.station_code AND n.score = s.score) AS original,
       r.included AS revised
FROM stations s LEFT JOIN revised r USING (station_code, score);

CREATE TEMP TABLE results AS
SELECT score, expected,
       first(list_contains(original, 'track_closure')) FILTER (station_code = 'ASD') AS unfiltered,
       first(list_contains(revised, 'track_closure')) FILTER (station_code = 'ASD') AS grounded,
       count(*) AS stations, sum(actual_departures) AS departures,
       sum(actual_departures) FILTER (station_code = 'ASD') AS amsterdam,
       count(DISTINCT station_code) = 5 AND count(*) = 5 AND departures = 96510
       AND amsterdam = 20456 AND unfiltered AND grounded = expected
       AND count(*) FILTER (station_code = 'ASD'
           AND list_has_all(revised, ['severe_weather', 'staffing_shortage'])) = 1
       AND count(*) FILTER (station_code = 'UT' AND revised = ['track_closure']) = 1 AS passed
FROM reports GROUP BY score, expected;

SELECT * EXCLUDE (passed) FROM results ORDER BY score;
SELECT CASE WHEN count(*) = 3 AND count(*) FILTER (passed) = 3
            THEN 'BOUNDARY_CHECKS_PASSED' ELSE error('Unexpected label or station total') END AS check_status
FROM results;
