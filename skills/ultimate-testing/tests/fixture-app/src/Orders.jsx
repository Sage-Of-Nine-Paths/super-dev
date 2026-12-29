import { useEffect, useState } from 'react';

export function Orders({ userId }) {
  const [orders, setOrders] = useState([]);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    fetch(`/api/users/${userId}/orders`).then((r) => r.json()).then(setOrders);
  }, [userId]);
  useEffect(() => {
    setInterval(() => setNow(Date.now()), 1000);
  }, []);
  return <ul data-now={now}>{orders.map((o) => <li key={o.id}>{o.total}</li>)}</ul>;
}
