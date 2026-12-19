-- Load one March 2025 Dutch Railways batch (BATCH_NO=1: Mar 1-15, 820,495 rows;
-- BATCH_NO=2: Mar 16-31, 857,922 rows) from services-2025-03.csv.gz into uc.default.services.
-- Expects BATCH_NO and NL_RAILWAY_DIR in the environment. Safe to rerun.
INSERT INTO uc.default.services (
    service_id,
    service_date,
    service_type,
    company,
    train_number,
    station_code,
    departure_time,
    departure_delay_min,
    is_cancelled,
    batch_no
)
SELECT
    "Service:RDT-ID" AS service_id,
    "Service:Date" AS service_date,
    "Service:Type" AS service_type,
    "Service:Company" AS company,
    "Service:Train number" AS train_number,
    "Stop:Station code" AS station_code,
    "Stop:Departure time" AS departure_time,
    coalesce("Stop:Departure delay", 0) AS departure_delay_min,
    -- RDT records cancellations either on an individual stop or across the entire train service;
    -- combining both flags captures every cancelled departure.
    coalesce("Stop:Departure cancelled", false) OR coalesce("Service:Completely cancelled", false) AS is_cancelled,
    getenv('BATCH_NO')::INTEGER AS batch_no
FROM read_csv_auto(getenv('NL_RAILWAY_DIR') || '/services-2025-03.csv.gz')
-- Terminal arrival stops have a NULL departure time; exclude them so rows count scheduled departures only.
WHERE "Stop:Departure time" IS NOT NULL
  AND CASE
        WHEN getenv('BATCH_NO')::INTEGER = 1 THEN "Service:Date" <= DATE '2025-03-15'
        WHEN getenv('BATCH_NO')::INTEGER = 2 THEN "Service:Date" > DATE '2025-03-15'
        ELSE false
      END
  -- Any surviving row marks the whole batch as loaded. Rerunning the batch
  -- after data:delete-cancelled must not bring cancelled departures back.
  AND NOT EXISTS (SELECT 1 FROM uc.default.services WHERE batch_no = getenv('BATCH_NO')::INTEGER);
