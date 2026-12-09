#!/bin/sh
set -eu
if [ "$#" -ne 1 ]; then echo "Usage: $0 /path/to/backup.dump" >&2; exit 2; fi
file=$1
[ ! -e "$file" ] || { echo "Backup already exists" >&2; exit 1; }
umask 077
tmp="${file}.tmp.$$"
trap 'rm -f "$tmp"' EXIT HUP INT TERM
docker compose exec -T operational-database pg_dump -U dataskunk -d dataskunk -Fc > "$tmp"
docker compose exec -T operational-database pg_restore -l < "$tmp" > /dev/null
mv "$tmp" "$file"
