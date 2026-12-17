#!/bin/sh
# Runs once, on first initialisation of the Postgres data volume.
# Creates a parallel database so the pytest suite can create and drop
# schemas without ever touching the development data.
#
# POSIX sh on purpose: the postgres:16-alpine image ships busybox sh only.
set -eu

TEST_DB="${POSTGRES_DB:-opsbridge}_test"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    SELECT 'CREATE DATABASE $TEST_DB OWNER $POSTGRES_USER'
    WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$TEST_DB')\gexec
EOSQL

echo "opsbridge: ensured test database '$TEST_DB'"
