#!/usr/bin/env bash
# Build vector tiles (PMTiles) for a state and publish them to the R2-backed tile Worker.
#
# Needs: tippecanoe (>= 2.17, writes .pmtiles), the `nazariya` CLI (services/), and wrangler logged in
#        (`npx wrangler login`). Optional: infra/tiles/out/roads.geojson from `nazariya load pmgsy --export-roads`.
# Usage:  infra/tiles/build.sh UP
set -euo pipefail
STATE="${1:-UP}"
ALIAS="$(echo "$STATE" | tr '[:upper:]' '[:lower:]')"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/out"; mkdir -p "$OUT"
BUCKET="${TILES_BUCKET:-nazariya-tiles}"
WRANGLER=(npx --yes wrangler --cwd "$HERE/../tiles-worker")

nazariya geo-export --level district --state-code "$STATE" --out "$OUT/districts.geojson"
nazariya geo-export --level ac       --state-code "$STATE" --out "$OUT/acs.geojson"

LAYERS=(-L districts:"$OUT/districts.geojson" -L acs:"$OUT/acs.geojson")
if [[ -f "$OUT/roads.geojson" ]]; then
  LAYERS+=(-L roads:"$OUT/roads.geojson")
fi

# Layer names ("districts", "acs", "roads") and the `code` property are what the web map expects (packages/map-config).
tippecanoe -o "$OUT/$ALIAS.pmtiles" --force "${LAYERS[@]}" \
  --minimum-zoom=4 --maximum-zoom=12 --detect-shared-borders --drop-densest-as-needed --extend-zooms-if-still-dropping

VERSION="$(date -u +%Y%m%d%H%M)"
KEY="$ALIAS-$VERSION.pmtiles"
"${WRANGLER[@]}" r2 object put "$BUCKET/$KEY" --file "$OUT/$ALIAS.pmtiles" --content-type application/octet-stream --remote

# Point the alias at the new archive (merging with existing aliases).
"${WRANGLER[@]}" r2 object get "$BUCKET/aliases.json" --file "$OUT/aliases.json" --remote 2>/dev/null || echo '{}' > "$OUT/aliases.json"
python3 - "$OUT/aliases.json" "$ALIAS" "$KEY" <<'PY'
import json, sys
path, alias, key = sys.argv[1:4]
try:
    data = json.load(open(path))
except Exception:
    data = {}
data[alias] = key
json.dump(data, open(path, "w"), indent=2)
PY
"${WRANGLER[@]}" r2 object put "$BUCKET/aliases.json" --file "$OUT/aliases.json" --content-type application/json --remote

echo "Published $KEY as '$ALIAS'. Tiles: <worker-url>/$ALIAS/{z}/{x}/{y}.mvt (live within ~60 s)."
