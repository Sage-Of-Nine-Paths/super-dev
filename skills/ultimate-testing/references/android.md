# Android

Google's emulator runs the app, [Maestro](https://github.com/mobile-dev-inc/maestro) does the taps, and `adb` takes the screenshot and the video. The app needs no changes.

**Not yet run on a real emulator.** The logic is tested with a stand-in phone, `tests/phonetest.mjs`. On the first real run, open `marked.png` and the video before you trust a result, and tell the user it is the first run.

## Set up

1. `ut android setup` shows what is there. An emulator from Android Studio is fine: go to step 3.
2. If parts are missing, tell the user the size, about 5 GB in the tool cache with 12 GB free, and that it means accepting [Google's terms](https://developer.android.com/studio/terms). After their yes: `ut android setup --accept-licenses`. Needs Java 17.
3. `ut android start` starts it without a window. Add `--avd NAME` for the user's own virtual phone. Nothing done in it is kept, and `ut finish` stops it.
4. Install the app: `adb -s emulator-5554 install app.apk`. On Google's emulator, the user's computer is `10.0.2.2`.

A real phone holds someone's data. Use one only after the user's yes, with `--device SERIAL --allow-device SERIAL`. Then the app's data is not wiped and the phone's settings stay as they are.

## Replay a bug

Same idea as in [replay](replay.md), with `app` in place of `url`:

```json
{"app": "com.example.shop",
 "steps": [{"name": "Open the cart", "tap": "Cart"},
           {"name": "Add a coupon", "into": {"id": "coupon"}, "type": "SAVE10"}],
 "bug": {"see": {"text": "Total: NaN"}, "note": "Total shows NaN after a coupon"}}
```

`ut replay ID --flow bug.json`

- **Steps:** `tap`, `long_press`, `type` (with `into`), `swipe` (up, down, left, right), `scroll_to`, `back`, `open` (a link), `offline` (true or false), `expect` (add `"gone": true` for hidden, `"within": 20000` to wait longer).
- **Find things** by text, or by `{"id": "..."}`. Text must match the whole label. It is a pattern, so `"Total.*"` works, and `$`, `.`, `(` and `+` need a backslash, written `\\` in JSON.
- **Bug:** `see` is required. `gone`, `mark` and `note` work as on the web. `hold: 5000` checks that the bug is still there after 5 seconds, for screens that seem stuck.
- **Data:** each try starts with the app's data wiped. Add `"keep_data": true` to the flow to keep it, or use `--reset` for data on a server.

If the replay itself fails, `ut` says so and gives no answer about the bug.

## Measure

```
ut android measure com.example.shop --flow buy.json --repeat 5
```

The flow must end on the screen where it began, so it can repeat. It saves:

| Number | From |
|---|---|
| time to open, middle of 5 cold starts | `am start -W` |
| slow frames, slowest 5% of frames | `dumpsys gfxinfo` |
| time to open again, screen rebuilt (`warm_start`) or still there (`hot_start`) | `am start -W` |
| memory in use: the app's own share (`memory`), and with shared parts (`rss`) | `dumpsys meminfo` |
| size on the phone | the installed files |
| crashes and freezes while it was measured | Android's event log |
| garbage collections, pauses, longest pause since the app opened | the runtime's own dump |

- **Use a release build.** A debug build is refused, because it is slower than what users get. `--debug-ok` measures it anyway, under another name (`shop-debug.*`).
- Anything the phone did not answer is printed as "not measured".
- Garbage collection needs an emulator made by `ut android setup`, or another without Google Play. Otherwise it is left out, never guessed.
- An emulator is good for comparing one run with the next. It does not show how fast a real phone is.

## Deeper numbers: write a test in the project

None of the recipes below have been tried here. Work in a copy made with `ut worktree NAME`. Prove each one first: add a 200 ms sleep and see the number rise. Save results with `ut metric shop.full_display 640 ms`.

- **Kotlin and Java:** Google's [Macrobenchmark](https://developer.android.com/topic/performance/benchmarking/macrobenchmark-overview). `StartupTimingMetric` gives the time until the content is there, if the app calls `reportFullyDrawn`. `FrameTimingMetric` gives late frames. Run it with and without a Baseline Profile. Google advises a real phone. Power needs a Pixel 6 or newer.
- **React Native and Expo:** make a release build, then use `ut android measure`. For slow JavaScript, record a [Hermes profile](https://reactnative.dev/docs/profile-hermes).
- **Flutter** draws its own frames, so slow frames do not show in `ut android measure`. Use `flutter drive --profile` with [`traceAction`](https://docs.flutter.dev/cookbook/testing/integration/profiling). It writes `missed_frame_build_budget_count` and `worst_frame_build_time_millis`.

## iPhone

Not built and not tried. It needs a Mac with Xcode. Write an XCTest performance test with [XCTMetric](https://developer.apple.com/documentation/xctest/xctmetric): `XCTApplicationLaunchMetric`, `XCTMemoryMetric`, `XCTCPUMetric`, `XCTHitchMetric`. Run it with `xcodebuild test` on a release build. Apple says a real device gives better numbers than the simulator. Maestro can do the taps in the simulator.
