// k6 load test. Requests arrive at a fixed rate, so a slow server cannot hide its queue.
//   ut.py load http://localhost:3000/ --name home --rate 200 --seconds 20
// Settings when you run it with k6 directly: URL, RATE, SECONDS, METHOD, BODY, HEADERS (JSON), STAGES (JSON, e.g. [{"target":500,"duration":"20s"}]), OUT (json file)
import http from 'k6/http';
import exec from 'k6/execution';
import { Trend, Counter } from 'k6/metrics';
const E = __ENV, url = E.URL, host = /^https?:\/\/(\[[^\]]+\]|[^/:?#]+)/.exec(url || '');
if (!host) throw new Error('set -e URL=...');
if (!/^(localhost|127\.0\.0\.1|\[::1\])$|\.(localhost|test)$/.test(host[1]) && E.ALLOW_HOST !== host[1]) throw new Error(`refused: ${host[1]} is not local. Get the user's OK, then pass -e ALLOW_HOST=${host[1]}`);
const rate = Number(E.RATE || 100), secs = Number(E.SECONDS || 20), P = [50, 60, 90, 95, 99, 99.9, 99.99];
const per = Number(E.PER_SECOND || 0); // ut limits: numbers for each second, by the second a request was sent
const pool = { timeUnit: '1s', preAllocatedVUs: Number(E.VUS || 50), maxVUs: Number(E.MAX_VUS || 500) };
export const options = {
  thresholds: Object.fromEntries(Array.from({ length: per }, (_, i) => ['ut_latency', 'ut_failed'].map((m) => [`${m}{s:${i}}`, ['max>=0']])).flat()), // k6 keeps a tag's numbers only when a threshold names it
  scenarios: {
    warmup: { executor: 'constant-arrival-rate', rate, duration: '2s', exec: 'warm', timeUnit: '1s', preAllocatedVUs: 20, maxVUs: 100 },
    main: E.STAGES ? { executor: 'ramping-arrival-rate', startRate: rate, stages: JSON.parse(E.STAGES), startTime: '3s', ...pool }
      : { executor: 'constant-arrival-rate', rate, duration: `${secs}s`, startTime: '3s', ...pool } },
  summaryTrendStats: ['count', 'max', ...P.map((p) => `p(${p})`)] };
const lat = new Trend('ut_latency', true);
const from = Number(E.FROM || 1), fill = (t, n) => t && t.replaceAll('{n}', n); // {n} is a new number in each request, for things that work only once
const send = (n) => http.request(E.METHOD || 'GET', fill(url, n), fill(E.BODY, n) || null, { headers: E.HEADERS ? JSON.parse(E.HEADERS) : {}, tags: { name: 'target' }, redirects: 0 }); // a redirect may lead to someone else's server
export function warm() { send(from + exec.scenario.iterationInTest); }
export default function () { const s = String(Math.floor((Date.now() - exec.scenario.startTime) / 1000)), r = send(from + rate * 2 + 10 + exec.scenario.iterationInTest); lat.add(r.timings.duration, { status: String(r.status), s }); if (r.status >= 300 && r.status < 400) moved.add(1); if (r.status === 0 || r.status >= 400) bad.add(r.timings.duration, { s }); }
const bad = new Trend('ut_failed', true), moved = new Counter('ut_redirects');
export function handleSummary(d) {
  const v = d.metrics.ut_latency ? d.metrics.ut_latency.values : { count: 0 }, n = v.count, ms = {};
  for (const p of P) { const need = Math.ceil(10 / (1 - p / 100) - 1e-6); ms['p' + p] = n >= need ? Number(v[`p(${p})`].toFixed(3)) : `needs ${need} samples`; } // 10 samples must lie beyond a percentile
  const dropped = d.metrics.dropped_iterations ? d.metrics.dropped_iterations.values.count : 0;
  const out = { url, samples: n, failed: d.metrics.ut_failed ? d.metrics.ut_failed.values.count : 0, latency_ms: { ...ms, max: n ? Number(v.max.toFixed(3)) : null }, not_sent: dropped, redirects: d.metrics.ut_redirects ? d.metrics.ut_redirects.values.count : 0 };
  if (per) out.per_second = Array.from({ length: per }, (_, i) => { const l = d.metrics[`ut_latency{s:${i}}`], f = d.metrics[`ut_failed{s:${i}}`]; return { n: l ? l.values.count : 0, p95: l && l.values.count ? l.values['p(95)'] : null, failed: f ? f.values.count : 0 }; });
  const warn = [];
  if (dropped) warn.push('the server or this machine could not keep up with the rate, so these latencies look better than users would see');
  if (out.failed) warn.push(`${out.failed} of ${n} requests failed and their times are counted too. A failed answer is often fast, so these latencies say little about a working request`);
  if (out.redirects) warn.push(`${out.redirects} of ${n} answers were redirects, which are not followed. A redirect is fast and says nothing about the page behind it. Test the address it leads to, or log in first`);
  if (warn.length) out.warning = warn.join('. ');
  const text = JSON.stringify(out, null, 2) + '\n';
  return E.OUT ? { stdout: text, [E.OUT]: text } : { stdout: text };
}
