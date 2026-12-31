# Native apps: what is different

- **Old versions live on.** Many people update late or never. The server must work with the old app, and the new app with the old server. A field that the app reads cannot vanish.
- **You cannot take it back.** A release goes through a store and takes days. Risky parts get a switch on the server, if the repo has such switches.
- **The system stops your app** at any time. What was typed, and where the person was, survives. Test it: go away, let the system close the app, come back.
- **The network comes and goes.** Decide for each action: refuse and say so, wait, or save here and send later. Sent later means it may arrive twice.
- **Permissions:** ask at the moment of use and say why. "No" has a way on. "Never ask again" too.
- **Stored on the phone:** a change of the local database needs a step from each old version. Secrets go into the secure store of the system.
- **Many devices:** small screen, large text, dark mode, turned screen, keyboard open, slow phone.
- **Look at it on a device or simulator.** Follow the design rules of the platform, and the parts that the app has already.
- **Both platforms in the repo?** Say if both get the feature now, and what is different.
