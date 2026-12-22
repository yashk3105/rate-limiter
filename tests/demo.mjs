// Runs the shared cases against the demo page's limiters: node tests/demo.mjs
import fs from "node:fs";
import { SlidingWindow, TokenBucket } from "../docs/limiter.js";

const read = (name) => JSON.parse(fs.readFileSync(new URL(`../shared-cases/${name}.json`, import.meta.url), "utf8")).cases;
const near = (a, b) => (a === null || b === null ? a === b : Math.abs(a - b) < 1e-6);
let failed = 0, cases = 0;
for (const [name, build] of [["token_bucket", (c, clock) => new TokenBucket(c.capacity, c.refill_per_second, clock)], ["sliding_window", (c, clock) => new SlidingWindow(c.limit, c.window_seconds, clock)]]) {
  for (const c of read(name)) {
    let now = 0; const limiter = build(c, () => now); cases++;
    c.steps.forEach((s, i) => {
      now = s.at; const r = limiter.allow(s.client, s.cost);
      if (r.allowed !== s.allowed || r.remaining !== s.remaining || !near(r.retryAfter, s.retry_after)) { failed++; console.log(`${name}, "${c.name}", step ${i + 1}: got ${JSON.stringify(r)}`); }
    });
  }
}
console.log(`${cases} shared cases, ${failed} failure(s)`);
process.exit(failed ? 1 : 0);
