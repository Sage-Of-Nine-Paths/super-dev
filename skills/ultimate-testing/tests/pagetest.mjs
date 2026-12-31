// Checks the web numbers against pages with planted problems and a healthy twin. No network. Run: node tests/pagetest.mjs
// Lighthouse is a stand-in here, so our own side is tested without a download. With the real one in the cache, one real run is added.
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import http from 'node:http'; import assert from 'node:assert/strict'; import { spawn, execFileSync } from 'node:child_process';
import { cls } from '../scripts/page.mjs';
process.env.UT_TELEMETRY ??= 'off';
const T = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ut-page-'))), at = (...p) => path.join(T, ...p), scripts = path.join(import.meta.dirname, '../scripts'), UT = path.join(scripts, 'ut.py');
const put = (f, text, mode) => { fs.mkdirSync(path.dirname(at(f)), { recursive: true }); fs.writeFileSync(at(f), text); if (mode) fs.chmodSync(at(f), mode); };

assert.equal(cls([[0, 0.1], [900, 0.1], [5000, 0.05]]), 0.2, 'shifts far apart are not added up'); assert.equal(cls([0, 900, 1800, 2700, 3600, 4500, 5400].map((t) => [t, 0.1])), 0.6, 'a group ends after 5 s'); assert.equal(cls([]), 0);

const wait = (ms) => `{const e=performance.now()+ms;while(performance.now()<e);}`.replace('ms', ms);
const page = (body, script = '') => `<!doctype html><html lang="en"><title>t</title><meta name="viewport" content="width=device-width"><h1>Shop</h1>${body}<script>${script}</script></html>`;
// what React tells its developer tools: Bad ran again with the same props, Good got new ones, Own changed its own state
const react = `const h=window.__REACT_DEVTOOLS_GLOBAL_HOOK__||{inject(){},onCommitFiberRoot(){}},F=(name,props,state,flags,alternate)=>({tag:0,flags,type:{displayName:name},memoizedProps:props,memoizedState:state===undefined?null:{queue:{},memoizedState:state,next:null},alternate,child:null,sibling:null});
h.inject({bundleType:0,version:'19'});const old=[F('Bad',{a:1},undefined,1,null),F('Good',{a:1},undefined,1,null),F('Own',{a:1},1,1,null)],now=[F('Bad',{a:1},undefined,1,old[0]),F('Good',{a:2},undefined,1,old[1]),F('Own',{a:1},2,1,old[2])];
const root=(l)=>{l.forEach((f,i)=>f.sibling=l[i+1]||null);return{current:{tag:3,flags:0,memoizedProps:null,alternate:null,child:l[0],sibling:null}}};h.onCommitFiberRoot(1,root(old));`;
const pages = {
  '/bad': page('<button id="b">Add</button><p id="p" style="height:300px;background:#ccc">text</p><a href="/good">Next</a>', `${react}setTimeout(()=>p.insertAdjacentHTML('beforebegin','<div style="height:200px">Late</div>'),150);const kept=[];b.onclick=()=>{${wait(150)}kept.push(Array.from({length:3000},(_,i)=>({n:i+Math.random()})));const d=document.createElement('div');d.append(document.createElement('i'));kept.push(d);h.onCommitFiberRoot(1,root(now));b.textContent='Added '+kept.length}`),
  '/ask': page('<button id="b">Delete</button><p id="p"></p>', `b.onclick=()=>{p.textContent=confirm('Really?')?'gone '+prompt('Why?'):'kept'}`),
  '/file': page('<button>Dead</button><a href="data:text/plain,hi" download="ticket.txt">Save</a>'),
  '/calls': page('<p id="p"></p>', `(async()=>{const g=()=>fetch('/api/five');await g();await Promise.all([g(),g()]);await g();p.textContent='all here'})()`),
  '/good': page('<button id="b">Add</button><a href="/bad">Next</a>', `b.onclick=()=>{b.textContent=b.textContent==='Add'?'Done':'Add'}`),
  '/dev': page('<p>dev</p><script type="module" src="/@vite/client"></script>') };
const server = http.createServer((q, s) => { if (q.url === '/api/five') return s.end('x'.repeat(5120)); const p = pages[q.url]; s.writeHead(p || q.url === '/@vite/client' ? 200 : 404, { 'content-type': p ? 'text/html' : 'text/javascript' }); s.end(p || ''); }).listen(0, '127.0.0.1'); await new Promise((r) => server.on('listening', r)); const base = `http://127.0.0.1:${server.address().port}`;

put('lh/core/index.js', `let n=0;export const desktopConfig={};export default async(url,o,config)=>{const v=[300,100,200][n++%3]*(config?1:10),a=(numericValue,x={})=>({numericValue,score:1,title:'',...x});return{lhr:{categories:{performance:{score:.9,auditRefs:[{id:'heavy',weight:1}]},accessibility:{score:1,auditRefs:[]},seo:{score:.8,auditRefs:[]}},audits:{'first-contentful-paint':a(v),'largest-contentful-paint':a(v),'total-byte-weight':a(2048),'resource-summary':a(0,{details:{items:[{resourceType:'total',requestCount:4},{resourceType:'script',transferSize:1024}]}}),heavy:{id:'heavy',score:0,title:'Too heavy',metricSavings:{LCP:40}}}},artifacts:{Trace:{traceEvents:[{name:'LayoutShift',ts:1e6,args:{data:{is_main_frame:true,had_recent_input:true,weighted_score_delta:.12}}}]}}}}`);
put('lh/package.json', '{"type":"module"}'); fs.mkdirSync(at('repo'));
const env = { ...process.env, UT_LIGHTHOUSE: at('lh') }; for (const k of ['UT_ROOT', 'UT_RUN', 'UT_RAW']) delete env[k];
const git = (...x) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.test', ...x], { cwd: at('repo') });
const sh = (cmd, args, extra = {}) => new Promise((done) => { const p = spawn(cmd, args, { cwd: at('repo'), env: { ...env, ...extra } }); let out = ''; p.stdout.on('data', (x) => out += x); p.stderr.on('data', (x) => out += x); p.on('close', (code) => done({ code, out })); });
const ut = (...args) => sh('python3', ['-B', UT, ...args]);
let run; const metrics = () => Object.fromEntries((fs.existsSync(path.join(run, 'metrics.jsonl')) ? fs.readFileSync(path.join(run, 'metrics.jsonl'), 'utf8').trim().split('\n') : []).map(JSON.parse).map((k) => [k.name, k.value])), fresh = () => fs.rmSync(path.join(run, 'metrics.jsonl'), { force: true });
const flow = async (name, url, steps, ...flags) => { put(name + '.json', JSON.stringify({ url: base + url, steps })); const r = await ut('exec', '--name', name, '--tail', '20', '--', 'node', path.join(scripts, 'browser.mjs'), at(name + '.json'), '--out', at('out', name), ...flags); assert.equal(r.code, 0, r.out); return JSON.parse(fs.readFileSync(at('out', name, 'result.json'), 'utf8')); };
try {
  git('init', '-q'); put('repo/.gitignore', 'dist\nnode_modules\n.env\n'); put('repo/package.json', JSON.stringify({ scripts: { build: 'vite build' }, dependencies: { vite: '8' } })); put('repo/src/main.js', 'one'); git('add', '-A'); git('commit', '-qm', 'one');
  await ut('init', '--feature', 'shop'); run = at('repo/.ultimate-testing/runs', fs.readFileSync(at('repo/.ultimate-testing/current'), 'utf8').trim());

  // 1. browser.mjs: planted problems are found, also after moving to another page
  const add = { name: 'add', click: { role: 'button' } }, bad = await flow('bad', '/bad', [{ wait: 300 }, add, { name: 'next', click: { role: 'link' } }], '--times', '1'), v = bad.vitals, m = metrics();
  assert.ok(v.cls > 0.02 && v.worst_interaction_ms >= 150 && v.pages.length === 2 && v.pages[1].cls === 0, 'kept across page loads: ' + JSON.stringify(v)); assert.ok(v.interaction_ms_by_step.add >= 150 && !(v.interaction_ms_by_step.next >= v.interaction_ms_by_step.add));
  assert.match(v.slow_frames[0].scripts[0].at, /^\/bad:\d+:\d+$/); assert.ok(v.fcp_ms > 0 && v.ttfb_ms > 0 && v.blocked_ms >= 50);
  assert.deepEqual([bad.react.renders, bad.react.unneeded, bad.react.steps.add.unneeded, bad.react.worst.map((w) => w.component)], [6, 1, 1, ['Bad']]);
  assert.ok(m['bad-flow.inp'] >= 150 && m['bad-flow.page_memory'] > 5 && m['bad-flow.unneeded_renders'] === 1 && 'bad-flow.gc_count' in m, JSON.stringify(m)); console.log('planted problems: found, with step and line');
  const good = await flow('good', '/good', [add], '--times', '1'), w = good.vitals; // healthy twin
  assert.ok(w.cls === 0 && w.worst_interaction_ms < v.worst_interaction_ms && w.slow_frames.every((f) => f.step === 'load' || !f.scripts.length) && /not measured/.test(good.react) && good.memory.detached_parts === 0, JSON.stringify(good)); console.log('healthy page: quiet');
  const del = { name: 'del', click: { role: 'button' } }, no = await flow('no', '/ask', [del, { expect: { text: 'kept' } }], '--times', '0'), yes = await flow('yes', '/ask', [{ ...del, answer: 'old' }, { expect: { text: 'gone old' } }], '--times', '0');
  assert.match(no.popups[0].answer, /cancelled/); assert.deepEqual(yes.popups.map((x) => [x.type, x.text, x.answer]), [['confirm', 'Really?', 'old'], ['prompt', 'Why?', 'old']]); console.log('pop-ups: answered as the step says, and reported');
  const dl = await flow('dl', '/file', [{ click: { role: 'button' } }, { name: 'save', click: { role: 'link' } }, { wait: 300 }], '--times', '0'); assert.deepEqual(dl.downloads, [{ step: 'save', name: 'ticket.txt' }]); console.log('saved files: reported');
  const row = (await flow('row', '/calls', [{ expect: { text: 'all here' } }], '--times', '0')).calls_by_step, sum = Object.values(row); assert.deepEqual([sum.reduce((n, s) => n + s.calls, 0), sum.reduce((n, s) => n + s.kb, 0)], [4, 20], JSON.stringify(row)); assert.equal(row.load?.in_a_row, 3, JSON.stringify(row)); console.log('calls: counted, weighed, and how many in a row');
  const early = await flow('early', '/bad', [{ wait: 300 }], '--times', '1', '--phone'); assert.ok(early.vitals.cls > 0.02, 'an early shift counts on a phone too: ' + JSON.stringify(early.vitals)); assert.ok(early.vitals.ttfb_ms >= 140 && metrics()['early-flow-phone.lcp'] > 0, 'slow line is on');
  const once = await flow('once', '/bad', [add], '--times', '0'); assert.ok(/not saved/.test(once.vitals.from) && !('once-flow.lcp' in metrics()), 'a recorded run never gives times');
  const leak = (await flow('leak', '/bad', [add], '--repeat', '6')).leak; assert.ok(leak.heap_mb.verdict === 'growing'); if (fs.existsSync(path.join(os.homedir(), '.cache/ultimate-testing/memlab-2.0.7'))) assert.match(JSON.stringify(leak.held_by), /kept/); assert.ok(!fs.readdirSync(at('out/leak')).some((f) => /snapshot|memlab/.test(f)), 'heap pictures are deleted');
  const calm = (await flow('calm', '/good', [add], '--repeat', '6')).leak; assert.ok(['heap_mb', 'dom_nodes', 'listeners'].every((k) => calm[k].verdict === 'stable') && !calm.held_by, JSON.stringify(calm)); console.log('leak: found and its holder named. No leak: quiet');

  // 2. ut page
  fresh(); let r = await ut('page', base + '/good', '--runs', '3'), k = metrics(); assert.equal(r.code, 0, r.out);
  assert.deepEqual([k['good-phone.lcp'], k['good-desktop.lcp']], [2000, 200], 'the middle of 3 runs'); assert.ok(k['good-phone.score'] === 90 && k['good-phone.cls'] === 0.12 && k['good.js_size'] === 1 && k['good.seo'] === 80, JSON.stringify(k)); assert.ok(!('good-phone.tbt' in k) && /tbt +phone not measured/.test(r.out) && /fix: Too heavy, up to 40 ms/.test(r.out), r.out); console.log('ut page: middle values saved');
  r = await ut('page', 'http://example.com\\@localhost/'); assert.ok(r.code === 2 && /refused/.test(r.out), 'Chrome would open example.com: ' + r.out);
  fresh(); r = await ut('page', base + '/dev'); assert.ok(r.code === 1 && /dev build \(Vite/.test(r.out)); r = await ut('page', base + '/dev', '--dev-ok', '--runs', '1'); assert.ok(r.code === 0 && /do not count/.test(r.out), r.out); assert.deepEqual(metrics(), {}); r = await ut('page', base + '/gone'); assert.ok(r.code === 1 && /answered 404/.test(r.out)); r = await ut('page', 'https://example.com/'); assert.ok(r.code === 2 && /refused/.test(r.out)); console.log('dev build, missing page, other host: refused');

  // 3. ut page --changed, with a stand-in for vite
  put('repo/node_modules/.bin/vite', `#!${process.execPath}\nconst fs=require('fs'),a=process.argv;if(a[2]==='build'){if(fs.readFileSync('src/main.js','utf8')==='broken'){console.log('syntax error');process.exit(1)}fs.mkdirSync('dist');fs.writeFileSync('dist/index.html','<!doctype html><title>'+fs.readFileSync('.env','utf8')+'</title><h1>'+fs.readFileSync('src/main.js','utf8'))}else require('http').createServer((q,s)=>{s.setHeader('content-type','text/html');s.end(fs.readFileSync('dist/index.html'))}).listen(+a[a.indexOf('--port')+1],'127.0.0.1')`, 0o755); put('repo/.env', 'KEY=1');
  r = await ut('page', '--changed'); assert.ok(r.code === 0 && /no page files changed/.test(r.out), r.out);
  put('repo/src/main.js', 'two'); put('repo/src/x.css', 'a{}'); r = await ut('page', '--changed', '--runs', '1'); assert.ok(r.code === 0 && /Vite in \./.test(r.out) && metrics()['home-phone.lcp'] > 0, r.out);
  put('repo/src/main.js', 'broken'); r = await ut('page', '--changed', '--runs', '1'); assert.ok(r.code === 2 && /build failed[\s\S]*vite build|vite build[\s\S]*build failed|syntax error/.test(r.out), r.out);
  put('repo/package.json', JSON.stringify({ scripts: { build: 'x', start: 'y' } })); r = await ut('page', '--changed'); assert.ok(r.code === 2 && /pass --build/.test(r.out), r.out);
  assert.ok(!fs.existsSync(at('repo/dist')) && fs.existsSync(at('repo/node_modules/.bin/vite')), 'the user\'s folder is left alone'); assert.ok(!git('worktree', 'list').toString().trim().includes('\n')); console.log('changed pages: built in a copy, measured, stopped');
  const real = path.join(os.homedir(), '.cache/ultimate-testing', `lighthouse-${JSON.parse(fs.readFileSync(path.join(scripts, 'tools.json'))).tools.lighthouse?.version}`, 'node_modules/lighthouse'), lh = process.env.UT_LIGHTHOUSE || (fs.existsSync(real) && real);
  if (lh) { fresh(); env.UT_LIGHTHOUSE = lh; r = await ut('page', base + '/bad', '--runs', '1', '--only', 'phone'); assert.ok(r.code === 0 && metrics()['bad-phone.cls'] > 0.02 && metrics()['bad.requests'] >= 1, r.out); console.log('real Lighthouse: answers, early shift counted'); } else console.log('real Lighthouse: not in the cache, not tried');
} finally { server.close(); server.closeAllConnections(); fs.rmSync(T, { recursive: true, force: true }); }
console.log('ok');
