import local from "./eslint-local/index.js";

export default [
  {
    files: ["src/**/*.{js,jsx,mjs}"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module" },
    plugins: { local },
    rules: {
      "local/no-timer-as-fix": "error",
      "no-restricted-syntax": [
        "error",
        {
          selector: "CallExpression[callee.name='useEffect'], CallExpression[callee.property.name='useEffect']",
          message: "useEffect is banned in product code. Derive the value during render, or use the framework API in src/framework/ (e.g. useSubscription). See the lint rule, not AGENTS.md.",
        },
      ],
      "no-restricted-imports": [
        "error",
        {
          paths: [{ name: "react", importNames: ["useEffect", "useLayoutEffect"], message: "Use the framework hooks in src/framework/ instead of useEffect/useLayoutEffect." }],
        },
      ],
    },
  },
  {
    files: ["src/electron-renderer/**"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          paths: [{ name: "react", importNames: ["useEffect", "useLayoutEffect"], message: "Use the framework hooks in src/framework/ instead of useEffect/useLayoutEffect." }],
          patterns: [{ group: ["**/electron-main/**", "electron-main/*"], message: "electron-renderer must not import electron-main (not even types): it pulls main-process code into the renderer and causes jank. Move the shared type to src/shared/." }],
        },
      ],
    },
  },
  {
    files: ["src/electron-main/**"],
    rules: {
      "no-restricted-imports": ["error", { patterns: [{ group: ["**/electron-renderer/**"], message: "electron-main must not import electron-renderer. Move the shared type to src/shared/." }] }],
    },
  },
  {
    files: ["src/framework/**"],
    rules: { "no-restricted-syntax": "off", "no-restricted-imports": "off", "local/no-timer-as-fix": "off" },
  },
];
