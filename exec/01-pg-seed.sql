-- task data:seed-pg updates the March targets and notes in place. It replaces
-- the labels in a separate transaction through exec/02-pg-load-note-labels.sql.

BEGIN;

-- Checklist: check new targets against exec/check-evidence.sql. If the station
-- codes change, update the examples in config/semantic-input.json too.
CREATE TABLE IF NOT EXISTS station_targets (
    station_code text NOT NULL,
    target_month date NOT NULL,
    target_departures integer NOT NULL CHECK (target_departures > 0),
    PRIMARY KEY (station_code, target_month)
);

COMMENT ON TABLE station_targets IS 'Monthly scheduled departure targets for five major Dutch railway megastations.';

INSERT INTO station_targets (station_code, target_month, target_departures) VALUES
    ('UT',  '2025-03-01', 31000),
    ('SHL', '2025-03-01', 20000),
    ('ASD', '2025-03-01', 21000),
    ('RTD', '2025-03-01', 17000),
    ('EHV', '2025-03-01', 10500)
ON CONFLICT (station_code, target_month) DO UPDATE
    SET target_departures = EXCLUDED.target_departures;

CREATE TABLE IF NOT EXISTS station_notes (
    note_id integer PRIMARY KEY,
    station_code text NOT NULL,
    noted_on date NOT NULL,
    author_role text NOT NULL,
    body text NOT NULL
);

COMMENT ON TABLE station_notes IS 'Station-control shift notes about one Dutch railway station on one day in March 2025.';

-- Keep note IDs and their expected labels together in config/hand-labels.json.
-- exec/check-evidence.sql uses these IDs to distinguish the following cases:
-- 1: confirmed positive (track_closure at UT)
-- 2: cancelled keyword false positive (mentions close/walkout, both cancelled at SHL)
-- 3: neighboring-entity reference (UT closed, EHV stayed open)
-- 4: overlapping two-cause note (severe_weather + staffing_shortage at ASD)
-- 5: ambiguous unsettled note in [0.3, 0.7] (gusty sleet near RTD)
-- 6: untestable causal claim (commuters working from home not in train service telemetry at RTD)
INSERT INTO station_notes (note_id, station_code, noted_on, author_role, body) VALUES
    (1, 'UT',  '2025-03-04', 'station controller',
     'Tracks 7 through 10 at Utrecht Centraal were closed from 06:30 to 11:00 after a switch failure on the south throat. Intercity departures backed up across the platform.'),
    (2, 'SHL', '2025-03-08', 'shift supervisor',
     'Maintenance crews planned to close the Schiphol Airport tunnel overnight on Saturday, and unions also warned of a walkout, but both were cancelled Friday afternoon. All tracks stayed open and departures ran normally.'),
    (3, 'EHV', '2025-03-12', 'station controller',
     'A signal fault closed the main tracks at Utrecht Centraal for three hours on Wednesday. Our platforms at Eindhoven Centraal stayed open and local departures held on schedule.'),
    (4, 'ASD', '2025-03-19', 'operations manager',
     'High gale winds snapped overhead catenary near Amsterdam Centraal at 07:00 and halted outbound services for two hours. The morning dispatch desk was also short five train drivers after flu callouts.'),
    (5, 'RTD', '2025-03-22', 'station controller',
     'Gusty sleet passed near Rotterdam Centraal late Saturday afternoon; a couple of drivers mentioned slippery railheads, though control did not declare a weather disruption.'),
    (6, 'RTD', '2025-03-27', 'dispatcher',
     'Evening platforms at Rotterdam Centraal felt less crowded because many commuters worked from home after the morning rain.')
ON CONFLICT (note_id) DO UPDATE
    SET station_code = EXCLUDED.station_code,
        noted_on = EXCLUDED.noted_on,
        author_role = EXCLUDED.author_role,
        body = EXCLUDED.body;

-- The loader keeps only 'yes' rows. A missing label cannot distinguish
-- a negative verdict from an unsettled one. The CSV preserves both.
CREATE TABLE IF NOT EXISTS note_labels (
    note_id integer NOT NULL REFERENCES station_notes (note_id),
    label text NOT NULL,
    probability double precision NOT NULL CHECK (probability BETWEEN 0 AND 1),
    PRIMARY KEY (note_id, label)
);

COMMENT ON TABLE note_labels IS 'Affirmative calibrated labels for station_notes: track_closure, labor_disruption, severe_weather, or staffing_shortage.';

GRANT SELECT ON station_targets, station_notes, note_labels TO readonly;

COMMIT;
