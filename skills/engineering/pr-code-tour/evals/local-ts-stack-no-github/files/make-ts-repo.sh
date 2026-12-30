#!/usr/bin/env bash
# Builds a small TypeScript service with two stacked branches and no remote.
set -eu
R=${1:-ratelimit}
rm -rf "$R"; mkdir -p "$R"; cd "$R"
git init -q -b main; git config user.email t@example.com; git config user.name Tester
mkdir -p src tests docs scripts
cat > src/config.ts <<'EOF'
export interface Config {
  port: number;
  upstreamUrl: string;
}

export function loadConfig(env: Record<string, string | undefined>): Config {
  return {
    port: Number(env.PORT ?? 8080),
    upstreamUrl: env.UPSTREAM_URL ?? "http://localhost:9000",
  };
}
EOF
cat > src/server.ts <<'EOF'
import http from "node:http";
import { loadConfig } from "./config";

const config = loadConfig(process.env);

export function handle(req: http.IncomingMessage, res: http.ServerResponse): void {
  // Proxy every request to the upstream, unchanged.
  const url = new URL(req.url ?? "/", config.upstreamUrl);
  fetch(url, { method: req.method })
    .then(async (r) => {
      res.writeHead(r.status);
      res.end(await r.text());
    })
    .catch(() => {
      res.writeHead(502);
      res.end("bad gateway");
    });
}

http.createServer(handle).listen(config.port);
EOF
echo "# ratelimit proxy" > README.md
git add -A; git commit -qm "proxy"

git checkout -qb limiter-1-bucket
cat > src/bucket.ts <<'EOF'
/**
 * A token bucket: `capacity` tokens, refilled at `refillPerSecond`.
 * Time is injected so tests do not sleep.
 */
export class TokenBucket {
  private tokens: number;
  private last: number;

  constructor(
    private readonly capacity: number,
    private readonly refillPerSecond: number,
    private readonly now: () => number = Date.now,
  ) {
    if (capacity <= 0) throw new Error("capacity must be positive");
    this.tokens = capacity;
    this.last = now();
  }

  /** Take `n` tokens if they are there; never goes below zero. */
  take(n = 1): boolean {
    this.refill();
    if (this.tokens < n) return false;
    this.tokens -= n;
    return true;
  }

  /** Milliseconds until `n` tokens will be available. */
  retryAfterMs(n = 1): number {
    this.refill();
    const missing = n - this.tokens;
    return missing <= 0 ? 0 : Math.ceil((missing / this.refillPerSecond) * 1000);
  }

  private refill(): void {
    const t = this.now();
    const elapsed = (t - this.last) / 1000;
    this.tokens = Math.min(this.capacity, this.tokens + elapsed * this.refillPerSecond);
    this.last = t;
  }
}
EOF
cat > tests/bucket.test.ts <<'EOF'
import { TokenBucket } from "../src/bucket";

test("refills over time and caps at capacity", () => {
  let t = 0;
  const b = new TokenBucket(2, 1, () => t);
  expect(b.take()).toBe(true);
  expect(b.take()).toBe(true);
  expect(b.take()).toBe(false);
  t = 1500;
  expect(b.take()).toBe(true);
  t = 100_000;
  expect(b.retryAfterMs(3)).toBe(1000);
});
EOF
cat > docs/limiter.md <<'EOF'
# Rate limiting

Each client gets a token bucket. This page explains the parameters at length.
EOF
git add -A; git commit -qm "token bucket"

git checkout -qb limiter-2-wire
cat > src/limiter.ts <<'EOF'
import { TokenBucket } from "./bucket";

export interface LimitConfig {
  capacity: number;
  refillPerSecond: number;
  maxClients: number;
}

/** One bucket per client key; the oldest client is evicted past `maxClients`. */
export class Limiter {
  private buckets = new Map<string, TokenBucket>();

  constructor(private readonly cfg: LimitConfig, private readonly now = Date.now) {}

  check(key: string): { ok: true } | { ok: false; retryAfterMs: number } {
    let b = this.buckets.get(key);
    if (!b) {
      if (this.buckets.size >= this.cfg.maxClients) {
        const oldest = this.buckets.keys().next().value as string;
        this.buckets.delete(oldest);
      }
      b = new TokenBucket(this.cfg.capacity, this.cfg.refillPerSecond, this.now);
      this.buckets.set(key, b);
    }
    return b.take() ? { ok: true } : { ok: false, retryAfterMs: b.retryAfterMs() };
  }
}

/** The client key: the first X-Forwarded-For hop, else the socket address. */
export function clientKey(headers: Record<string, string | string[] | undefined>, remote?: string): string {
  const fwd = headers["x-forwarded-for"];
  const first = (Array.isArray(fwd) ? fwd[0] : fwd)?.split(",")[0]?.trim();
  return first || remote || "unknown";
}
EOF
python3 - <<'PY'
p='src/config.ts'; s=open(p).read()
s=s.replace('''  upstreamUrl: string;
}''','''  upstreamUrl: string;
  limit: LimitConfig;
}''')
s='import { LimitConfig } from "./limiter";\n\n'+s
s=s.replace('''    upstreamUrl: env.UPSTREAM_URL ?? "http://localhost:9000",
''','''    upstreamUrl: env.UPSTREAM_URL ?? "http://localhost:9000",
    limit: {
      capacity: Number(env.RATE_CAPACITY ?? 20),
      refillPerSecond: Number(env.RATE_REFILL ?? 5),
      maxClients: Number(env.RATE_MAX_CLIENTS ?? 10_000),
    },
''')
open(p,'w').write(s)
p='src/server.ts'; s=open(p).read()
s=s.replace('import { loadConfig } from "./config";','import { loadConfig } from "./config";\nimport { Limiter, clientKey } from "./limiter";')
s=s.replace('''const config = loadConfig(process.env);
''','''const config = loadConfig(process.env);
const limiter = new Limiter(config.limit);
''')
s=s.replace('''  // Proxy every request to the upstream, unchanged.
''','''  const verdict = limiter.check(clientKey(req.headers, req.socket.remoteAddress));
  if (!verdict.ok) {
    res.writeHead(429, { "Retry-After": String(Math.ceil(verdict.retryAfterMs / 1000)) });
    res.end("too many requests");
    return;
  }
  // Proxy every request to the upstream, unchanged.
''')
open(p,'w').write(s)
PY
cat > tests/limiter.test.ts <<'EOF'
import { Limiter, clientKey } from "../src/limiter";

test("evicts the oldest client", () => {
  const l = new Limiter({ capacity: 1, refillPerSecond: 1, maxClients: 2 }, () => 0);
  l.check("a"); l.check("b"); l.check("c");
  expect(l.check("a")).toEqual({ ok: true });
});

test("takes the first forwarded hop", () => {
  expect(clientKey({ "x-forwarded-for": "1.1.1.1, 2.2.2.2" })).toBe("1.1.1.1");
});
EOF
cat > scripts/bench.ts <<'EOF'
// Helper probe: hammer the limiter and print throughput.
import { Limiter } from "../src/limiter";
const l = new Limiter({ capacity: 20, refillPerSecond: 5, maxClients: 10_000 });
let ok = 0;
for (let i = 0; i < 1_000_000; i++) if (l.check(String(i % 50_000)).ok) ok++;
console.log("allowed", ok);
EOF
echo "Set RATE_CAPACITY, RATE_REFILL and RATE_MAX_CLIENTS." >> docs/limiter.md
git add -A; git commit -qm "wire the limiter into the proxy"
git checkout -q main
