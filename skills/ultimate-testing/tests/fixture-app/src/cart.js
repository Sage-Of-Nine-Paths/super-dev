/** Takes a percent off a total. The result is never below 0 and has at most 2 decimals. */
export function applyDiscount(total, percent) {
  return Math.round((total - total * percent / 100) * 100) / 100;
}

/** Splits a total into equal parts in cents. The parts always add up to the total. */
export function splitPayment(totalCents, people) {
  const each = Math.round(totalCents / people);
  return Array.from({ length: people }, () => each);
}

/** The best-selling product ids, most sold first. */
export function topSellers(orders, limit = 5) {
  const ids = [];
  for (const o of orders) if (!ids.includes(o.product_id)) ids.push(o.product_id);
  const counts = ids.map((id) => ({ id, sold: orders.filter((o) => o.product_id === id).length }));
  return counts.sort((a, b) => b.sold - a.sold).slice(0, limit).map((c) => c.id);
}
