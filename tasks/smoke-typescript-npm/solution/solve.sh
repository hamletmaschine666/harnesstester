#!/usr/bin/env bash
# Reference solution (Harbor oracle agent): a minimal TypeScript project in /app.
set -euo pipefail
cd "${WORKDIR:-/app}"
mkdir -p src

cat > package.json <<'JSON'
{
  "name": "app",
  "version": "1.0.0",
  "private": true,
  "type": "module",
  "scripts": {
    "build": "tsc -p tsconfig.json",
    "test": "vitest run"
  },
  "devDependencies": {
    "@types/node": "22.20.8",
    "@vitest/coverage-v8": "5.1.2",
    "typescript": "7.0.2",
    "vitest": "5.1.2"
  }
}
JSON

cat > tsconfig.json <<'JSON'
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "NodeNext",
    "moduleResolution": "NodeNext",
    "outDir": "dist",
    "rootDir": "src",
    "strict": true,
    "types": ["node"]
  },
  "include": ["src/**/*.ts"],
  "exclude": ["src/**/*.test.ts"]
}
JSON

cat > src/add.ts <<'TS'
export function add(a: number, b: number): number {
  return a + b;
}
TS

cat > src/main.ts <<'TS'
import { add } from "./add.js";

const [a, b] = process.argv.slice(2);
if (a === undefined || b === undefined) {
  console.error("usage: node dist/main.js <a> <b>");
  process.exit(2);
}
console.log(String(add(Number(a), Number(b))));
TS

cat > src/add.test.ts <<'TS'
import { describe, expect, it } from "vitest";
import { add } from "./add.js";

describe("add", () => {
  it("adds two numbers", () => {
    expect(add(2, 3)).toBe(5);
  });

  it("adds negative numbers", () => {
    expect(add(-7, 4)).toBe(-3);
  });
});
TS
