// ruleid: no-zero-timeout
setTimeout(() => setOpen(true), 0);
// ruleid: no-zero-timeout
setTimeout(flush);
// ruleid: no-zero-timeout
window.setTimeout(fix, 0);
// ok: no-zero-timeout
setTimeout(retry, 5000);
