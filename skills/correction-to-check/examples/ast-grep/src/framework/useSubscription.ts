import { useEffect, useState } from "react";
export function useSubscription<T>(store: { get(): T; subscribe(f: () => void): () => void }) {
  const [v, setV] = useState(store.get());
  useEffect(() => store.subscribe(() => setV(store.get())), [store]);
  return v;
}
