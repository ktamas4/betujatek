// Runs the page script from index.html and checks the weighted draw.
// Usage: node scripts/simulate_sampling.mjs
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const html = fs.readFileSync(join(root, "index.html"), "utf8");
const js = html.match(/<script>([\s\S]*)<\/script>/)[1];

function makeEl(id) {
  const classes = new Set();
  return {
    id,
    href: "",
    textContent: "",
    classList: {
      add(...xs) { for (const x of xs) classes.add(x); },
      remove(...xs) { for (const x of xs) classes.delete(x); },
    },
    classes,
    addEventListener() {},
  };
}
const els = {};
const document = {
  getElementById(id) { return (els[id] ??= makeEl(id)); },
  querySelector() { return makeEl("icon"); },
  addEventListener() {},
};

let api;
try {
  api = new Function(
    "document",
    "navigator",
    `${js}\nreturn {L, SW, EW, VB, gen, pairOk, pick, set, A, B};`,
  )(document, { vibrate() {} });
} catch (err) {
  console.error("page script failed to load:", err);
  process.exit(1);
}

const { L, SW, EW, VB, gen, pairOk, set, A, B } = api;
const fail = (msg) => { console.error(msg); process.exit(1); };

if (L.length !== 40 || SW.length !== 40 || EW.length !== 40) fail("letter/weight length");
if (VB.length !== 200) fail(`bitmask is ${VB.length} bytes, expected 200`);
const n = SW.reduce((s, x) => s + x, 0);
if (n !== 71150 || EW.reduce((s, x) => s + x, 0) !== n) fail(`weight sum ${n}`);
const oe = L.indexOf("Ö");
if (EW[oe] !== 0) fail("Ö should not be an ending letter");
for (let i = 0; i < 40; i++) if (pairOk(i, oe)) fail("Ö ending pair marked possible");
if (!pairOk(L.indexOf("B"), L.indexOf("DZS"))) fail("bridzs pair B-DZS missing");
if (!pairOk(L.indexOf("DZS"), L.indexOf("L"))) fail("dzsungel pair DZS-L missing");
if (!pairOk(L.indexOf("K"), L.indexOf("S"))) fail("common pair K-S missing");
if (!L.includes(A.textContent) || !L.includes(B.textContent)) {
  fail(`initial letters not in the alphabet: ${A.textContent}|${B.textContent}`);
}
const initial = `${A.textContent}|${B.textContent}`;

set(A, "CS");
if (!A.classes.has("l2") || A.classes.has("l3")) fail("CS should use the two-letter size");
set(A, "DZS");
if (!A.classes.has("l3") || A.classes.has("l2")) fail("DZS should use the three-letter size");
set(A, "A");
if (A.classes.has("l2") || A.classes.has("l3")) fail("A should use the one-letter size");

const samples = 100000;
const seenS = new Map(L.map((letter) => [letter, 0]));
const seenE = new Map(L.map((letter) => [letter, 0]));
let repeats = 0;
let prev = "";
for (let i = 0; i < samples; i++) {
  gen(false);
  const a = A.textContent;
  const b = B.textContent;
  if (!L.includes(a) || !L.includes(b)) fail(`drew unknown letter ${a}|${b}`);
  if (!pairOk(L.indexOf(a), L.indexOf(b))) fail(`drew impossible pair ${a}|${b}`);
  if (`${a}|${b}` === prev) repeats++;
  prev = `${a}|${b}`;
  seenS.set(a, seenS.get(a) + 1);
  seenE.set(b, seenE.get(b) + 1);
}
if (repeats) fail(`${repeats} immediate pair repeats`);
if (seenE.get("Ö")) fail("Ö was drawn as an ending letter");

let worst = 0;
let worstDesc = "";
for (const [letter, count] of seenS) {
  const target = (100 * SW[L.indexOf(letter)]) / n;
  const got = (100 * count) / samples;
  const diff = Math.abs(got - target);
  if (target >= 1 && diff > 0.6) fail(`start ${letter} off by ${diff.toFixed(3)} pp`);
  if (diff > worst) { worst = diff; worstDesc = `start ${letter} ${diff.toFixed(3)} pp`; }
}
for (const [letter, count] of seenE) {
  const target = (100 * EW[L.indexOf(letter)]) / n;
  const got = (100 * count) / samples;
  const diff = Math.abs(got - target);
  if (target >= 1 && diff > 0.6) fail(`end ${letter} off by ${diff.toFixed(3)} pp`);
  if (diff > worst) { worst = diff; worstDesc = `end ${letter} ${diff.toFixed(3)} pp`; }
}

gen(true);
await new Promise((resolve) => setTimeout(resolve, 250));
if (!L.includes(A.textContent) || !L.includes(B.textContent)) fail("animated draw failed");

console.log(`page script ok: initial ${initial}, ${samples} draws, 0 impossible pairs, 0 repeats, largest gap ${worstDesc}`);
