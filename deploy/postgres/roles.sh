#!/bin/sh
# Runs once, when PostgreSQL initialises an empty data directory.
# Creates the two login roles the application uses. Migrations grant their privileges.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$POSTGRES_APP_PASSWORD" \
  -v readonly_password="$POSTGRES_READONLY_PASSWORD" <<'SQL'
CREATE ROLE praxis_app LOGIN PASSWORD :'app_password';
CREATE ROLE praxis_readonly LOGIN PASSWORD :'readonly_password';
SQL
