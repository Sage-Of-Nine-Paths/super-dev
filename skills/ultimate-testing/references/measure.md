# What is worth measuring

For a server, a worker or a desktop program, in any language. Start at the top. Stop when the time is used up.

## Always

| Measure | Bug it shows | How |
|---|---|---|
| Live memory per request, after a full clean-up | memory leak | `ut leak` |
| True memory and its peak | out-of-memory crash, high hosting cost | `ut watch` |
| Open files and sockets | connections or files never closed | `ut watch` |
| CPU time per request | slow code, also on a busy computer | `ut watch --requests N` |
| p50, p95, p99 and failed requests | slow or broken for some users | `ut load` |
| Longest garbage collection pause | random slow requests | `ut probe`, `ut gclog` |
| Event-loop delay (Node) | one request blocks all others | `ut probe` |
| Limit, overload and recovery | site stays down after a busy minute | `ut limits` |
| Wait for a free database connection | pool too small, or a connection never given back | the pool's own numbers |

## When there is time

| Measure | Bug it shows | How |
|---|---|---|
| Time to open port and to first answer | slow deploys, failed health checks | `ut startup`, `ut serve` |
| Threads, goroutines or tasks | work that never ends | `ut watch`, [stacks](stacks.md) |
| Share of time in garbage collection, memory made per second | hot code that makes much waste | `ut probe`, the runtime's profiler |
| Time stopped by a CPU limit | slow only in a container | `ut watch` on Linux |
| Disk and network bytes | too much logging, large answers | `ut watch` for disk |
| Queue length | workers fall behind | the queue's own numbers |
| Container image size | slow deploys | `docker image ls` |

## Leave out

- Virtual memory (VSS). A small Python program shows 420 GB on macOS.
- The number of collections alone. Many short ones are fine.
- Minor page faults and context switches alone. Look only when CPU time is high and nobody knows why.
- Energy on a shared computer. Other programs change it.

## Limits and recovery

```
ut limits http://localhost:3000/api/x --name products --start 50
```

It doubles the load until p95 jumps, requests fail or requests cannot be sent. It repeats each bad step once. It then sends 1.5 times too much for 10 seconds, drops back, and times how long the server needs to be normal. It takes one to three minutes. Run it on a local copy only.

- `DID NOT RECOVER` is a finding. Look for a queue without a limit, missing timeouts, and retries that add load.
- k6 uses the same CPU as the server, so the true limit is higher. Use the number to compare before and after.
- On a busy computer the limit looks lower. Run it again when it is quiet.

## Start-up

```
ut startup --name api --ready http://localhost:3000/ -- node server.js
ut startup --name tool -- ./mytool --version
```

It starts the program 3 times and saves the middle value. The first start after a reboot is slower than any of these.

## Memory words

- **Footprint** (macOS): the number Activity Monitor shows. `ut watch` uses it.
- **PSS** (Linux): shared memory is divided between the programs that use it. Sums over workers are right.
- **RSS**: used only when the others cannot be read, and labelled. macOS compresses idle memory, so RSS can fall during a leak: 21 MB shown, 78 MB in use. On Linux a sum of RSS counts shared memory many times.

Compare numbers from the same system only.

`ut limits` ran on macOS. The Linux part of `ut watch` was tested on made-up system files, not on a Linux computer.
