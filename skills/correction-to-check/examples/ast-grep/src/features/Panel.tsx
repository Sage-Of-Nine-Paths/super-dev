import { useEffect, useState } from "react";
export function Panel() {
  const [open, setOpen] = useState(false);
  // open the panel after mount
  useEffect(() => { setOpen(true); }, []);
  return open;
}
