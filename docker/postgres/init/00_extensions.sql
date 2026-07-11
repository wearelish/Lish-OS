-- ============================================================
-- Lish OS — PostgreSQL initialisation
-- Runs once on first container start (docker-entrypoint-initdb.d)
-- ============================================================

-- Enable common extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "btree_gin";

-- Set timezone for the database
ALTER DATABASE lishos SET timezone TO 'UTC';
