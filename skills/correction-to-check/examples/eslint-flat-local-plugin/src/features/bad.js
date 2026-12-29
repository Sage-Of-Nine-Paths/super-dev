import { useEffect, useState } from "react";
export function Panel() {
  const [open, setOpen] = useState(false);
  useEffect(() => { setOpen(true); }, []);
  setTimeout(() => setOpen(true), 0);
  requestAnimationFrame(() => setOpen(false));
  return open;
}
