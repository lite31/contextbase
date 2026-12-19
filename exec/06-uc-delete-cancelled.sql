-- Delete cancelled departures from uc.default.services (77,079 rows in March 2025, leaving 1,601,338 valid).
-- Flips Amsterdam Centraal (ASD) from 21,712 to 20,456 departures, below its 21,000 monthly target.
DELETE FROM uc.default.services
WHERE is_cancelled;
