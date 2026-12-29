import { useState } from "react";
import { useSubscription } from "../framework/hooks.js";
export function Panel({ store }) {
  const [open] = useState(true);
  const value = useSubscription(store);
  setTimeout(() => store.retry(), 5000);
  return open && value;
}
