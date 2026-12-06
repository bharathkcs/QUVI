// Web quality gate (W6/W7): no file over 800 lines, no function over 50 lines, no `!important`, no explicit `any`,
// one global :focus-visible and one reduced-motion rule. Uses the TypeScript compiler API already in devDependencies.
// Run: npm test (gate + its own regression tests in scripts/quality.test.mjs).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const DIRS = ["app", "components", "lib"];
const MAX_FILE_LINES = 800;
const MAX_FUNCTION_LINES = 50;
// Global rules that must be defined exactly once across app/*.css (a second, unlayered copy silently wins).
const SINGLE_GLOBAL_RULES = { ":focus-visible": /(^|[\s};]):focus-visible\s*\{/gm, "prefers-reduced-motion": /prefers-reduced-motion/g };

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    return statSync(full).isDirectory() ? walk(full) : [full];
  });
}

function parse(file, source) {
  const kind = file.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  return ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, kind);
}

function functionName(node, sf) {
  if (node.name) return { name: node.name.getText(sf), anonymous: false };
  const parent = node.parent;
  if (parent && (ts.isVariableDeclaration(parent) || ts.isPropertyAssignment(parent))) return { name: parent.name.getText(sf), anonymous: false };
  const { line } = sf.getLineAndCharacterOfPosition(node.getStart(sf));
  return { name: `<anonymous@${line + 1}>`, anonymous: true };
}

const isFunctionLike = (n) => ts.isFunctionDeclaration(n) || ts.isFunctionExpression(n) || ts.isArrowFunction(n) || ts.isMethodDeclaration(n);

export function longFunctions(file, source) {
  const sf = parse(file, source);
  const found = [];
  const visit = (node) => {
    if (isFunctionLike(node)) {
      const start = sf.getLineAndCharacterOfPosition(node.getStart(sf)).line;
      const lines = sf.getLineAndCharacterOfPosition(node.getEnd()).line - start + 1;
      if (lines > MAX_FUNCTION_LINES) found.push({ ...functionName(node, sf), lines });
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** Counts `any` type keywords from the AST, so comments/strings never match and generic positions never escape. */
export function explicitAnyCount(file, source) {
  let count = 0;
  const visit = (node) => {
    if (node.kind === ts.SyntaxKind.AnyKeyword) count += 1;
    ts.forEachChild(node, visit);
  };
  visit(parse(file, source));
  return count;
}

export function duplicateKeys(keys) {
  return [...new Set(keys.filter((k, i) => keys.indexOf(k) !== i))];
}

export function globalRuleCounts(cssSources) {
  const text = cssSources.join("\n");
  return Object.fromEntries(Object.entries(SINGLE_GLOBAL_RULES).map(([name, re]) => [name, (text.match(re) || []).length]));
}

function loadAllowlist() {
  const { debt } = JSON.parse(readFileSync(join(ROOT, "scripts", "function-allowlist.json"), "utf8"));
  return new Set(debt.map((d) => d.key));
}

function checkFunctions(rel, source, ctx) {
  const fns = longFunctions(rel, source);
  for (const name of duplicateKeys(fns.map((f) => f.name))) ctx.problems.push(`${rel}:${name}: two long functions share this key; rename one`);
  for (const fn of fns) {
    const key = `${rel}:${fn.name}`;
    ctx.overLimit.add(key);
    if (fn.anonymous) ctx.problems.push(`${key}: ${fn.lines} lines; anonymous long functions cannot be allowlisted, name or split it`);
    else if (!ctx.allowlist.has(key)) ctx.problems.push(`${key}: ${fn.lines} lines (max ${MAX_FUNCTION_LINES})`);
  }
}

function checkFile(file, ctx) {
  const rel = relative(ROOT, file).replace(/\\/g, "/");
  const source = readFileSync(file, "utf8");
  const lines = source.split("\n").length;
  if (lines > MAX_FILE_LINES) ctx.problems.push(`${rel}: ${lines} lines (max ${MAX_FILE_LINES})`);
  if (file.endsWith(".css")) {
    if (/!\s*important/.test(source)) ctx.problems.push(`${rel}: uses !important`);
    ctx.css.push(source);
    return;
  }
  const anys = explicitAnyCount(file, source);
  if (anys) ctx.problems.push(`${rel}: ${anys} explicit any`);
  checkFunctions(rel, source, ctx);
}

function main() {
  const ctx = { problems: [], overLimit: new Set(), allowlist: loadAllowlist(), css: [] };
  const files = DIRS.flatMap((d) => walk(join(ROOT, d))).filter((f) => /\.(tsx?|css)$/.test(f));
  for (const file of files) checkFile(file, ctx);
  for (const key of ctx.allowlist) if (!ctx.overLimit.has(key)) ctx.problems.push(`${key}: allowlisted but now within limits; remove it`);
  for (const [name, n] of Object.entries(globalRuleCounts(ctx.css))) if (n !== 1) ctx.problems.push(`app/*.css: global ${name} rule defined ${n} times (want exactly 1)`);
  if (ctx.problems.length) {
    console.error(`quality gate: ${ctx.problems.length} problem(s)\n  ${ctx.problems.join("\n  ")}`);
    process.exit(1);
  }
  console.log(ctx.allowlist.size === 0 ? `quality gate: ${files.length} files ok; 50-line limit met (allowlist empty)`
    : `quality gate: ${files.length} files ok; 50-line limit NOT yet met: ${ctx.allowlist.size} long functions are tracked debt in scripts/function-allowlist.json`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
