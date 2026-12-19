-- Recreate managed Iceberg tables in Unity Catalog (uc.default) for Dutch Railways (March 2025).
-- Kept separate from exec/04-uc-load-static.sql so DuckDB 1.5.5 avoids HTTP 409 branch-create conflicts.
-- Checklist: the station and tariff inserts in exec/04-uc-load-static.sql
-- depend on column order. For service columns, check the batch load, cancellation
-- delete, rollup, and evidence queries. Table names also drive exec/uc/uc_check.py.

DROP TABLE IF EXISTS uc.default.stations;
DROP TABLE IF EXISTS uc.default.services;
DROP TABLE IF EXISTS uc.default.tariffs;

CREATE TABLE uc.default.stations (
    station_id BIGINT,
    station_code VARCHAR,
    station_name VARCHAR,
    country VARCHAR,
    station_type VARCHAR,
    geo_lat DOUBLE,
    geo_lng DOUBLE
);

CREATE TABLE uc.default.services (
    service_id BIGINT,
    service_date DATE,
    service_type VARCHAR,
    company VARCHAR,
    train_number BIGINT,
    station_code VARCHAR,
    departure_time TIMESTAMPTZ,
    departure_delay_min BIGINT,
    is_cancelled BOOLEAN,
    batch_no INT
);

CREATE TABLE uc.default.tariffs (
    station1 VARCHAR,
    station2 VARCHAR,
    tariff_units BIGINT
);
