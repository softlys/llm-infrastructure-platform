import core from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";
const config = [
  ...core,
  ...ts,
  {
    ignores: [
      ".next/**",
      "coverage/**",
      "test-results/**",
      "next-env.d.ts",
      "playwright-report/**",
    ],
  },
];

export default config;
