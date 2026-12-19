-- Replaces note_labels with affirmative (verdict = 'yes') rows from stdin CSV.
-- Used by both `task data:seed-pg` (from config/hand-labels.json) and
-- `task data:load-note-labels` (from data/note-labels.csv written by scripts/classify_notes.py).

BEGIN;

CREATE TEMP TABLE note_labels_csv (
    note_id integer NOT NULL,
    label text NOT NULL,
    probability double precision NOT NULL,
    verdict text NOT NULL
) ON COMMIT DROP;

-- pstdin reads the CSV from the caller while psql reads commands from this file.
-- HEADER skips the first row. Column order must match CSV_HEADER in scripts/classify_notes.py.
\copy note_labels_csv FROM pstdin WITH (FORMAT csv, HEADER true)

-- Keep both writes in one transaction so readers never see the gap between them.
DELETE FROM note_labels;
INSERT INTO note_labels (note_id, label, probability)
SELECT note_id, label, probability
FROM note_labels_csv
WHERE verdict = 'yes';

COMMIT;
