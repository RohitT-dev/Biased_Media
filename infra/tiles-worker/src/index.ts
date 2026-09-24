/**
 * Cloudflare Worker: serves PMTiles archives stored in R2 as standard z/x/y tiles.
 *   GET /{alias}/{z}/{x}/{y}.mvt   vector tile (204 when empty)
 *   GET /{alias}.json              TileJSON
 *   GET /healthz
 * `aliases.json` in the bucket maps a stable alias ("up") to a versioned archive ("up-202609241200.pmtiles"),
 * so publishing new tiles is an upload + alias update, no redeploy. Responses go through the edge cache.
 */
import { Compression, EtagMismatch, PMTiles, ResolvedValueCache, type RangeResponse, type Source } from "pmtiles";

import { contentTypeFor, corsOrigin, parseTileJsonPath, parseTilePath, resolveArchive } from "./routes.ts";

export interface Env {
  BUCKET: R2Bucket;
  ALLOWED_ORIGINS: string;
  CACHE_CONTROL?: string;
}

class KeyNotFoundError extends Error {}

class R2Source implements Source {
  constructor(
    private env: Env,
    private key: string,
  ) {}

  getKey(): string {
    return this.key;
  }

  async getBytes(offset: number, length: number, _signal?: AbortSignal, etag?: string): Promise<RangeResponse> {
    const resp = await this.env.BUCKET.get(this.key, {
      range: { offset, length },
      onlyIf: etag ? { etagMatches: etag } : undefined,
    });
    if (!resp) throw new KeyNotFoundError(`archive ${this.key} not found`);
    const body = resp as R2ObjectBody;
    if (!("body" in body) || !body.body) throw new EtagMismatch();
    return {
      data: await body.arrayBuffer(),
      etag: body.etag,
      cacheControl: body.httpMetadata?.cacheControl,
      expires: body.httpMetadata?.cacheExpiry?.toISOString(),
    };
  }
}

async function nativeDecompress(buf: ArrayBuffer, compression: Compression): Promise<ArrayBuffer> {
  if (compression === Compression.None || compression === Compression.Unknown) return buf;
  if (compression === Compression.Gzip) {
    const stream = new Response(buf).body!.pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream).arrayBuffer();
  }
  throw new Error("unsupported compression");
}

// Module-level caches survive between requests on the same isolate.
const DIRECTORY_CACHE = new ResolvedValueCache(25, undefined, nativeDecompress);
let aliasCache: { at: number; value: Record<string, string> } | null = null;

async function aliases(env: Env): Promise<Record<string, string>> {
  if (aliasCache && Date.now() - aliasCache.at < 60_000) return aliasCache.value;
  const obj = await env.BUCKET.get("aliases.json");
  const value = obj ? ((await obj.json()) as Record<string, string>) : {};
  aliasCache = { at: Date.now(), value };
  return value;
}

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    const allow = corsOrigin(request.headers.get("Origin"), env.ALLOWED_ORIGINS);
    const baseHeaders = new Headers({ Vary: "Origin" });
    if (allow) baseHeaders.set("Access-Control-Allow-Origin", allow);

    if (request.method === "OPTIONS") {
      baseHeaders.set("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS");
      baseHeaders.set("Access-Control-Max-Age", "86400");
      return new Response(null, { status: 204, headers: baseHeaders });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405, headers: baseHeaders });
    }
    if (url.pathname === "/healthz") return new Response("ok", { headers: baseHeaders });

    const tile = parseTilePath(url.pathname);
    const tjName = tile ? null : parseTileJsonPath(url.pathname);
    const name = tile?.name ?? tjName;
    if (!name) return new Response("not found", { status: 404, headers: baseHeaders });
    const key = resolveArchive(name, await aliases(env));

    // Edge cache keyed by archive version: publishing a new archive (alias change) never serves stale tiles.
    const cache = caches.default;
    const cacheKey = new Request(`${url.origin}${url.pathname}?v=${encodeURIComponent(key)}`, { method: "GET" });
    const cached = await cache.match(cacheKey);
    if (cached) {
      const res = new Response(cached.body, cached);
      baseHeaders.forEach((v, k) => res.headers.set(k, v));
      return res;
    }

    const cacheControl = env.CACHE_CONTROL ?? "public, max-age=3600";
    const respond = (body: BodyInit | null, status: number, contentType?: string): Response => {
      const headers = new Headers(baseHeaders);
      headers.set("Cache-Control", cacheControl);
      if (contentType) headers.set("Content-Type", contentType);
      const res = new Response(body, { status, headers });
      if (status === 200 || status === 204) ctx.waitUntil(cache.put(cacheKey, res.clone()));
      return res;
    };

    try {
      const archive = new PMTiles(new R2Source(env, key), DIRECTORY_CACHE, nativeDecompress);

      if (tjName) {
        const tj = await archive.getTileJson(`${url.origin}/${name}`);
        return respond(JSON.stringify(tj), 200, "application/json");
      }
      const header = await archive.getHeader();
      if (tile!.z < header.minZoom || tile!.z > header.maxZoom) return respond(null, 204);
      const data = await archive.getZxy(tile!.z, tile!.x, tile!.y);
      if (!data) return respond(null, 204);
      return respond(data.data, 200, contentTypeFor(tile!.ext));
    } catch (e) {
      if (e instanceof KeyNotFoundError) return new Response("tileset not found", { status: 404, headers: baseHeaders });
      return new Response("tile error", { status: 500, headers: baseHeaders });
    }
  },
};
