-- Creates or updates the dedicated readonly role used by scripts/classify_notes.py, Auto Ontology, and MCP queries.
-- `task pg:readonly` sets reader_password via stdin before running this file.
-- Safe to rerun: updates the password and grants inside one transaction.

BEGIN;

-- CREATE ROLE has no IF NOT EXISTS, so \gexec runs it only when the role is missing.
SELECT 'CREATE ROLE readonly' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'readonly')
\gexec

ALTER ROLE readonly NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN PASSWORD :'reader_password';

-- DBNAME is psql's connected database variable.
GRANT CONNECT ON DATABASE :"DBNAME" TO readonly;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, readonly;
GRANT USAGE ON SCHEMA public TO readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO readonly;
-- Future tables created by the MiniPG superuser in public become readable automatically.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO readonly;

COMMIT;
