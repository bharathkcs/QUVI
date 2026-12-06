// Regression tests for the web quality gate. Run: node --test scripts/quality.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { explicitAnyCount, longFunctions, duplicateKeys, globalRuleCounts } from "./quality.mjs";

const body = (n) => Array.from({ length: n }, (_, i) => `  const v${i} = ${i};`).join("\n");

test("explicit any is found in generic positions the old regex missed", () => {
  for (const src of ["let a: Record<string, any> = {};", "let b: Array<any> = [];", "let c: Promise<any>;", "let d: string | any;", "type E<T = any> = T;", "function f<T extends any>(x: T) { return x; }"]) {
    assert.equal(explicitAnyCount("x.ts", src), 1, src);
  }
});

test("the word any in comments and strings is not an explicit any", () => {
  assert.equal(explicitAnyCount("x.ts", "// foo: any thing\nconst s = 'bar: any value';"), 0);
});

test("two long functions with the same name in one file are reported as a duplicate key", () => {
  const src = `function a() {\n${body(55)}\n}\nconst o = { a() {\n${body(55)}\n} };`;
  const keys = longFunctions("x.ts", src).map((f) => f.name);
  assert.deepEqual(duplicateKeys(keys), ["a"]);
});

test("anonymous long functions are flagged as not allowlistable", () => {
  const src = `[1].map(function () {\n${body(55)}\n});`;
  const [fn] = longFunctions("x.ts", src);
  assert.equal(fn.anonymous, true);
});

test("global focus and reduced-motion rules are counted across files", () => {
  const counts = globalRuleCounts([":focus-visible { outline: 0; }\n.a:focus-visible { x: 1; }", "@media (prefers-reduced-motion: reduce) { * { a: 0; } }"]);
  assert.equal(counts[":focus-visible"], 1);
  assert.equal(counts["prefers-reduced-motion"], 1);
});
