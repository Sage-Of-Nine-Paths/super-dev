const TIMERS = new Set(["setTimeout", "requestAnimationFrame", "requestIdleCallback", "queueMicrotask"]);

function calleeName(node) {
  const c = node.callee;
  if (c.type === "Identifier") return c.name;
  if (c.type === "MemberExpression" && !c.computed && c.property.type === "Identifier"
      && c.object.type === "Identifier" && ["window", "globalThis", "self"].includes(c.object.name)) {
    return c.property.name;
  }
  return null;
}

/** @type {import("eslint").Rule.RuleModule} */
export default {
  meta: {
    type: "problem",
    docs: { description: "Disallow timers used to paper over ordering or render bugs" },
    schema: [],
    messages: {
      zeroDelay:
        "{{name}}(..., 0) hides an ordering bug instead of fixing it. Find the state owner and derive the value, or use the framework's scheduler (e.g. a Dune/React state update). Do not add a comment to justify it.",
      frame:
        "{{name}} is not allowed in product code: it defers work to dodge a render/ordering bug. Fix the data flow instead; if you need scheduling, use the framework scheduling API.",
    },
  },
  create(context) {
    return {
      CallExpression(node) {
        const name = calleeName(node);
        if (!name || !TIMERS.has(name)) return;
        if (name === "setTimeout") {
          const delay = node.arguments[1];
          const isZero = !delay || (delay.type === "Literal" && delay.value === 0);
          if (isZero) context.report({ node, messageId: "zeroDelay", data: { name } });
          return;
        }
        context.report({ node, messageId: "frame", data: { name } });
      },
    };
  },
};
