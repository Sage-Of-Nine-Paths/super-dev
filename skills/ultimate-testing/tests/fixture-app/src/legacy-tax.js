export function legacyTax(total) {
  if (total < 0) return 0;
  return Math.round(total * 0.175 * 100) / 100;
}
