import { DatabaseSync } from 'node:sqlite';
export const db = new DatabaseSync(process.env.DB_FILE || ':memory:');
db.exec(`CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, name TEXT, price REAL, stock INTEGER);
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, product_id INTEGER, body TEXT);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, user TEXT, product_id INTEGER, total REAL);`);
if (!db.prepare('SELECT count(*) n FROM products').get().n) {
  const p = db.prepare('INSERT INTO products(name, price, stock) VALUES(?,?,?)'), r = db.prepare('INSERT INTO reviews(product_id, body) VALUES(?,?)');
  for (let i = 1; i <= 30; i++) { p.run(`Product ${i}`, i * 1.1, 5); r.run(i, 'Good'); }
}
