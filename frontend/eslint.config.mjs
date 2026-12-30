import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Vendored from the Fluid Functionalism registry via `shadcn add`.
    // Not ours to lint: editing these to satisfy rules would diverge them
    // from upstream and break `shadcn add --diff` when they are updated.
    "components/ui/**",
    "components/fluid-hover-highlight.tsx",
    "hooks/**",
    "lib/sidebar-menu-grid.ts",
    "lib/{springs,font-weight,surface-classes,elevated,size-context,shape-context,icon-context,surface-context}.*",
  ]),
]);

export default eslintConfig;
