// Runs before every build. Stops it when the code uses a name that does not exist.
// The bundler does not notice those: the page opens, and the button that needs the name does nothing.
// That is how the Customers list and the quotation Email button broke on 19 December 2026.
import { ESLint } from "eslint";
import globals from "globals";

const eslint = new ESLint({
  overrideConfigFile: true,
  overrideConfig: [{
    files: ["**/*.{js,jsx}"],
    languageOptions: { ecmaVersion: "latest", sourceType: "module", parserOptions: { ecmaFeatures: { jsx: true } }, globals: { ...globals.browser, ...globals.jest, process: "readonly" } },
    linterOptions: { reportUnusedDisableDirectives: "off" },
    rules: { "no-undef": "error", "no-unreachable": "error", "no-dupe-keys": "error", "no-const-assign": "error" },
  }],
});
const found = (await eslint.lintFiles(["src"])).flatMap((f) => f.messages
  .filter((m) => m.fatal || ["no-undef", "no-unreachable", "no-dupe-keys", "no-const-assign"].includes(m.ruleId))
  .map((m) => `${f.filePath}:${m.line} ${m.message}`));
if (found.length) { console.error(found.join("\n")); process.exit(1); }
console.log("No undefined names.");
