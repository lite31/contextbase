-- Run once after exec/03-uc-schema.sql. These inserts append to both tables.
-- Load tariffs even though the rollup ignores them. The reader check needs
-- a real table that exists but is off limits to the reader.

INSERT INTO uc.default.stations
SELECT id, code, name_long, country, type, geo_lat, geo_lng
FROM read_parquet(getenv('NL_RAILWAY_DIR') || '/stations.parquet');

INSERT INTO uc.default.tariffs
SELECT station1, station2, price
FROM read_parquet(getenv('NL_RAILWAY_DIR') || '/tariffs.parquet');
