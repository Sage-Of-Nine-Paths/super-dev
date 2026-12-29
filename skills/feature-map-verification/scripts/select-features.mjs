#!/usr/bin/env node
// Map changed files to feature-map entries using a touchmap (glob<TAB>feature-id per line).
// Usage: node select-features.mjs --map <features/touchmap.tsv> [--base origin/main] [--files a,b,c]
// Prints JSON: { features: [...], unmapped: [...] }. Exit 1 when a changed file maps to nothing,
// so the agent must either add a touchmap line or state why the file has no user-facing effect.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const args = process.argv.slice(2);
const flag = (k) => { const i = args.indexOf(`--${k}`); return i >= 0 ? args[i + 1] : undefined; };
const mapFile = flag('map');
if (!mapFile || !fs.existsSync(mapFile)) {
  console.error('usage: select-features.mjs --map <touchmap.tsv> [--base <ref>] [--files a,b]');
  process.exit(2);
}

let files;
if (flag('files')) files = flag('files').split(',').filter(Boolean);
else {
  const base = flag('base') || 'HEAD';
  const git = (a) => execFileSync('git', a, { encoding: 'utf8' }).split('\n').filter(Boolean);
  files = [...new Set([...git(['diff', '--name-only', base]), ...git(['ls-files', '--others', '--exclude-standard'])])];
}

const rules = fs.readFileSync(mapFile, 'utf8').split('\n')
  .map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))
  .map((l) => { const [glob, id] = l.split('\t'); return { glob, id }; })
  .filter((r) => r.glob && r.id);

const features = new Map();
const unmapped = [];
for (const f of files) {
  const hits = rules.filter((r) => path.matchesGlob(f, r.glob));
  if (!hits.length) unmapped.push(f);
  for (const h of hits) features.set(h.id, [...(features.get(h.id) || []), f]);
}

const result = {
  changed: files.length,
  features: [...features].map(([id, by]) => ({ id, because: by })),
  unmapped,
};
process.stdout.write(JSON.stringify(result, null, 2) + '\n');
process.exit(unmapped.length ? 1 : 0);
