/** Pure request helpers (unit-tested without the Workers runtime). */

export interface TileRequest {
  name: string;
  z: number;
  x: number;
  y: number;
  ext: string;
}

const TILE_RE = /^\/([a-z0-9][a-z0-9_-]{0,63})\/(\d{1,2})\/(\d{1,7})\/(\d{1,7})\.(mvt|pbf|png|jpg|webp)$/;
const TILEJSON_RE = /^\/([a-z0-9][a-z0-9_-]{0,63})\.json$/;

export function parseTilePath(pathname: string): TileRequest | null {
  const m = TILE_RE.exec(pathname);
  if (!m) return null;
  const [, name, z, x, y, ext] = m;
  const zi = Number(z);
  const max = 2 ** zi;
  if (zi > 22 || Number(x) >= max || Number(y) >= max) return null;
  return { name: name!, z: zi, x: Number(x), y: Number(y), ext: ext! };
}

export function parseTileJsonPath(pathname: string): string | null {
  return TILEJSON_RE.exec(pathname)?.[1] ?? null;
}

/** Returns the value for Access-Control-Allow-Origin, or null when the origin is not allowed. */
export function corsOrigin(origin: string | null, allowed: string): string | null {
  if (!origin) return null;
  const list = allowed.split(",").map((s) => s.trim()).filter(Boolean);
  if (list.includes("*")) return "*";
  return list.includes(origin) ? origin : null;
}

/** alias → archive object key. Aliases come from aliases.json in the bucket; default is "<alias>.pmtiles". */
export function resolveArchive(alias: string, aliases: Record<string, string>): string {
  const key = aliases[alias] ?? `${alias}.pmtiles`;
  return key.endsWith(".pmtiles") ? key : `${key}.pmtiles`;
}

export function contentTypeFor(ext: string): string {
  switch (ext) {
    case "png":
      return "image/png";
    case "jpg":
      return "image/jpeg";
    case "webp":
      return "image/webp";
    default:
      return "application/x-protobuf";
  }
}
