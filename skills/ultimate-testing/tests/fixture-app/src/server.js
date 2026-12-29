import http from 'node:http';
import fs from 'node:fs';
import { db } from './db.js';
import { charge } from './payments.js';
import { topSellers } from './cart.js';
import { supportPrompt } from './prompt.js';

const recent = [];

const json = (res, code, body) => { res.writeHead(code, { 'content-type': 'application/json' }); res.end(JSON.stringify(body)); };
const read = async (req) => { let s = ''; for await (const c of req) s += c; return JSON.parse(s || '{}'); };

function listProducts() {
  const items = db.prepare('SELECT * FROM products ORDER BY id').all();
  for (const p of items) p.reviews = db.prepare('SELECT body FROM reviews WHERE product_id = ?').all(p.id);
  return items;
}

async function buy({ user, productId }) {
  const p = db.prepare('SELECT * FROM products WHERE id = ?').get(productId);
  if (!p) return [404, { error: 'No such product' }];
  if (p.stock < 1) return [409, { error: 'Sold out' }];
  await charge(user, p.price);
  db.prepare('UPDATE products SET stock = stock - 1 WHERE id = ?').run(productId);
  const { lastInsertRowid } = db.prepare('INSERT INTO orders(user, product_id, total) VALUES(?,?,?)').run(user, productId, p.price);
  return [200, { order: Number(lastInsertRowid), total: p.price }];
}

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  recent.push({ at: Date.now(), headers: { ...req.headers }, url: req.url, trace: 'x'.repeat(50) + Math.random() });
  try {
    if (url.pathname === '/') return res.writeHead(200, { 'content-type': 'text/html' }).end(fs.readFileSync(new URL('../public/index.html', import.meta.url)));
    if (url.pathname === '/api/products') return json(res, 200, listProducts());
    if (url.pathname === '/api/search') return json(res, 200, db.prepare(`SELECT id, name, price FROM products WHERE name LIKE '%${url.searchParams.get('q')}%'`).all());
    if (url.pathname === '/api/buy' && req.method === 'POST') return json(res, ...await buy(await read(req)));
    if (url.pathname.startsWith('/api/orders/')) {
      if (!req.headers['x-user']) return json(res, 401, { error: 'Sign in' });
      const o = db.prepare('SELECT * FROM orders WHERE id = ?').get(url.pathname.split('/').pop());
      return json(res, o ? 200 : 404, o || { error: 'No such order' });
    }
    if (url.pathname === '/api/top') return json(res, 200, topSellers(db.prepare('SELECT product_id FROM orders').all()));
    if (url.pathname === '/api/support') return json(res, 200, { system: supportPrompt('Tiny Shop') });
    json(res, 404, { error: 'Not found' });
  } catch (e) { json(res, 500, { error: 'Something went wrong' }); }
}).listen(process.env.PORT || 3000, '127.0.0.1');
