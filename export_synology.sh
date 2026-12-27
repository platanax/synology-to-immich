#!/usr/bin/env bash
# Export Synology Photos albums ("synofoto" database) as JSON,
# for synology_vers_immich_albums.py.
#
# Run over SSH on the NAS, with an administrator account (sudo required).
# Read-only: nothing is modified in the database.
#
# Usage: ./export_synology.sh [output_file]      (default: ./albums_synology.json)
# Optional variable: SYNOFOTO_DB (default: synofoto)

set -euo pipefail

DB="${SYNOFOTO_DB:-synofoto}"
SORTIE="${1:-albums_synology.json}"

# Absolute output path (we change directory below)
case "$SORTIE" in
  /*) ;;
  *)  SORTIE="$PWD/$SORTIE" ;;
esac

command -v sudo >/dev/null || { echo "Error: sudo not found." >&2; exit 1; }
PSQL="$(command -v psql || true)"
[ -n "$PSQL" ] || { echo "Error: psql not found on this system." >&2; exit 1; }

# The current directory must be readable by the postgres user
cd /tmp

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

echo "Requesting administrator rights..."
sudo -v

echo "Reading database '$DB'..."
sudo -u postgres env PGOPTIONS='-c default_transaction_read_only=on' \
  "$PSQL" -d "$DB" -At -v ON_ERROR_STOP=1 > "$TMP" <<'SQL'
select json_agg(t) from (
  select a.id as album_id, a.name as album, pa.name as proprietaire,
         pf.name as espace, f.name as dossier, u.filename as fichier
  from normal_album a
  join user_info pa on pa.id = a.id_user
  join many_item_has_many_normal_album m on m.id_normal_album = a.id
  join unit u on u.id_item = m.id_item and u.is_major
  join folder f on f.id = u.id_folder
  join user_info pf on pf.id = u.id_user
  order by a.id, f.name, u.filename
) t;
SQL

# Check the result
if ! head -c 1 "$TMP" | grep -q '\['; then
  echo "Error: the export is empty or invalid (no album found?)." >&2
  exit 1
fi

install -m 600 "$TMP" "$SORTIE"
echo "Export written to: $SORTIE (readable only by you)"
echo
echo "Albums per owner:"
awk '/"album_id"/ {
       match($0, /"album_id":[0-9]+/);        id = substr($0, RSTART + 11, RLENGTH - 11)
       match($0, /"proprietaire":"[^"]*"/);   p  = substr($0, RSTART + 16, RLENGTH - 17)
       if (!seen[p, id]++) n[p]++
       lignes++
     }
     END { for (p in n) print "  " n[p], p; print "  (" lignes " photos in total)" }' "$SORTIE" | sort -rn
