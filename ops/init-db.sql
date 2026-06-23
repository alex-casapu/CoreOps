-- Extensions initialized at first container boot.
-- pgvector/pgvector:pg16 image ships pgvector pre-compiled.
-- pg_partman is NOT included in the base image — install the OS package
-- in a custom Dockerfile when needed (see docs/dev-log/week-0.md).

CREATE EXTENSION IF NOT EXISTS vector;

-- pg_partman: uncomment when running a custom image that has pg_partman installed.
-- CREATE EXTENSION IF NOT EXISTS pg_partman;
