import { RuleTester } from "eslint";
import rule from "./no-timer-as-fix.js";

const ruleTester = new RuleTester({ languageOptions: { ecmaVersion: 2024, sourceType: "module" } });
ruleTester.run("no-timer-as-fix", rule, {
  valid: [
    "setTimeout(retry, 5000);",
    "const d = 250; setTimeout(fn, d);",
    "scheduler.schedule(fn);",
    "obj.requestAnimationFrame(fn);",
  ],
  invalid: [
    { code: "setTimeout(() => setOpen(true), 0);", errors: [{ messageId: "zeroDelay" }] },
    { code: "setTimeout(fix);", errors: [{ messageId: "zeroDelay" }] },
    { code: "window.setTimeout(fix, 0);", errors: [{ messageId: "zeroDelay" }] },
    { code: "requestAnimationFrame(() => measure());", errors: [{ messageId: "frame" }] },
    { code: "globalThis.requestIdleCallback(work);", errors: [{ messageId: "frame" }] },
    { code: "queueMicrotask(flush);", errors: [{ messageId: "frame" }] },
  ],
});
console.log("no-timer-as-fix: RuleTester passed");
