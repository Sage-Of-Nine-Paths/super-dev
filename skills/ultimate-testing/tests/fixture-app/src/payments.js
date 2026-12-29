export async function charge(user, amount) {
  await new Promise((r) => setTimeout(r, 5));
  return { user, amount };
}

// TODO: refunds, needed for the returns page
export async function refund(orderId) {
  throw new Error('not implemented');
}
