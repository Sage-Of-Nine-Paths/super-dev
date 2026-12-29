import { useEffect, useState } from "react";
export function useSubscription(store) {
  const [v, setV] = useState(store.get());
  useEffect(() => store.subscribe(() => setV(store.get())), [store]);
  return v;
}
