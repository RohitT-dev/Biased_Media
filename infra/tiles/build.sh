#!/usr/bin/env bash
# Build UP vector tiles (PMTiles) and upload to Cloudflare R2.
# Needs: tippecanoe (>= 2.17, writes .pmtiles directly), the `nazariya` CLI, and rclone configured for R2 (remote "r2").
set -euo pipefail
STATE="${1:-UP}"
OUT="$(dirname "$0")/out"; mkdir -p "$OUT"

nazariya geo-export --level district --state-code "$STATE" --out "$OUT/districts.geojson"
nazariya geo-export --level ac       --state-code "$STATE" --out "$OUT/acs.geojson"

# Layer names ("districts", "acs") and the `code` property are what the web map expects (packages/map-config).
tippecanoe -o "$OUT/${STATE,,}.pmtiles" --force \
  -L districts:"$OUT/districts.geojson" \
  -L acs:"$OUT/acs.geojson" \
  --minimum-zoom=4 --maximum-zoom=12 --no-tile-size-limit --detect-shared-borders

VERSION="$(date +%Y%m%d%H%M)"
rclone copyto "$OUT/${STATE,,}.pmtiles" "r2:nazariya-tiles/${STATE,,}-${VERSION}.pmtiles"
echo "Uploaded ${STATE,,}-${VERSION}.pmtiles — point the tile Worker alias '${STATE,,}' at it."
