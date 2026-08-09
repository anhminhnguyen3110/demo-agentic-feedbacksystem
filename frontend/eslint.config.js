import js from "@eslint/js"
import globals from "globals"
import reactHooks from "eslint-plugin-react-hooks"
import reactRefresh from "eslint-plugin-react-refresh"
import tseslint from "typescript-eslint"
import eslintConfigPrettier from "eslint-config-prettier"

export default tseslint.config(
  { ignores: ["dist"] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    files: ["**/*.{ts,tsx}"],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    plugins: {
      "react-hooks": reactHooks,
      "react-refresh": reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "react-refresh/only-export-components": ["warn", { allowConstantExport: true }],
      // React 18 codebase, no Compiler - the reset-before-fetch/reset-before-subscribe
      // pattern this rule flags is intentional here, not a bug.
      "react-hooks/set-state-in-effect": "warn",
    },
  },
  // Must stay last: turns off eslint's own formatting-related rules so Prettier is
  // the single source of truth for formatting and the two tools never disagree.
  eslintConfigPrettier,
)
