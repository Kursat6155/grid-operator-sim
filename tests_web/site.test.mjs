import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative } from "node:path";

import { makeRng, SeededRandom } from "../web/js/physics/random.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, "..", "web");
const read = (path) => readFileSync(path, "utf8");

function listFiles(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...listFiles(path));
    else out.push(path);
  }
  return out;
}

test("seeded random numbers are reproducible and in range", () => {
  const a = makeRng(42, 7);
  const b = makeRng(42, 7);
  const c = makeRng(43, 7);
  const seqA = Array.from({ length: 20 }, () => a.next());
  const seqB = Array.from({ length: 20 }, () => b.next());
  const seqC = Array.from({ length: 20 }, () => c.next());
  assert.deepEqual(seqA, seqB);
  assert.notDeepEqual(seqA, seqC);
  for (const value of seqA) {
    assert.ok(value >= 0 && value < 1);
  }
  const rng = new SeededRandom(5);
  for (let i = 0; i < 50; i += 1) {
    const value = rng.exponential(2.5);
    assert.ok(value > 0 && Number.isFinite(value));
  }
  const shuffled = makeRng(1).shuffle([1, 2, 3, 4, 5]);
  assert.deepEqual([...shuffled].sort((x, y) => x - y), [1, 2, 3, 4, 5]);
});

test("page contains the required credits and disclaimer", () => {
  const html = read(join(WEB, "index.html"));
  assert.ok(html.includes("A teaching model, not an operational tool."));
  assert.ok(html.includes("Supported by National Energy SO Open Data"));
  assert.ok(html.includes("IEEE Reliability Test System 1979"));
  assert.ok(html.includes("IEEE PES Power Grid Library v23.07"));
  assert.ok(html.includes("CC BY 4.0"));
  assert.ok(html.includes("Kürşat Deniz"));
  assert.ok(html.includes("28 April 2025"));
  assert.ok(html.includes("Six short levels"));
});

test("static site has no external scripts, styles, fonts or audio", () => {
  const html = read(join(WEB, "index.html"));
  const css = read(join(WEB, "styles.css"));
  assert.ok(!/<script[^>]+src\s*=\s*["']https?:/i.test(html));
  assert.ok(!/<link[^>]+rel\s*=\s*["']stylesheet["'][^>]+href\s*=\s*["']https?:/i.test(html));
  assert.ok(!/@import\s+url\(\s*["']?https?:/i.test(css));
  assert.ok(!/@font-face/i.test(css));
  assert.ok(!/<audio/i.test(html));
  assert.ok(!html.includes("<script src=\"http"));
});

test("only local data files are fetched by the browser code", () => {
  const files = listFiles(join(WEB, "js"));
  const fetchCalls = [];
  for (const file of files) {
    const text = read(file);
    for (const match of text.matchAll(/fetch\(\s*([^,)]+)/g)) {
      fetchCalls.push({ file: relative(WEB, file), call: match[1].trim() });
    }
    assert.ok(!/XMLHttpRequest|WebSocket|navigator\.sendBeacon/.test(text), file);
    assert.ok(!/new\s+Audio\(/.test(text), file);
  }
  assert.ok(fetchCalls.length > 0);
  for (const item of fetchCalls) {
    assert.ok(item.call.includes("./data/"), `${item.file}: ${item.call}`);
  }
});

test("data files and vectors exist with enough cases", () => {
  const network = JSON.parse(read(join(WEB, "data", "network.json")));
  const gb = JSON.parse(read(join(WEB, "data", "gb2019.json")));
  const freq = JSON.parse(read(join(WEB, "data", "vectors_frequency.json")));
  const netVec = JSON.parse(read(join(WEB, "data", "vectors_network.json")));
  const casc = JSON.parse(read(join(WEB, "data", "vectors_cascade.json")));
  const voltage = JSON.parse(read(join(WEB, "data", "vectors_voltage.json")));
  const ref = JSON.parse(read(join(WEB, "data", "reference.json")));
  assert.equal(network.case.buses.length, 24);
  assert.equal(network.case.generators.length, 33);
  assert.equal(network.case.branches.length, 38);
  assert.equal(gb.observed["2019-08-09"].times.length, 181);
  assert.equal(gb.observed["2019-08-09"].times[180], 180);
  assert.equal(network.level5.candidate_branches.length, 6);
  assert.equal(network.level5.dispatch.O1.length, 320);
  assert.ok(freq.cases.length >= 5);
  assert.ok(netVec.cases.length >= 20);
  assert.ok(casc.cases.length >= 50);
  assert.ok(voltage.measures.length === 12);
  assert.ok(voltage.measures.every((m) => m.times_s.length === 91));
  assert.equal(voltage.measures[0].times_s[90], 90);
  assert.ok(ref.des_storm["50"].O0 && ref.des_storm["50"].O2);
});

test("CSS defines light, dark, focus, reduced-motion and mobile rules", () => {
  const css = read(join(WEB, "styles.css"));
  assert.ok(css.includes("prefers-color-scheme: dark"));
  assert.ok(css.includes('data-theme="dark"'));
  assert.ok(css.includes(":focus-visible"));
  assert.ok(css.includes("prefers-reduced-motion: reduce"));
  assert.ok(css.includes("max-width: 360px") || css.includes("max-width: 680px"));
  assert.ok(css.includes("min-height: 46px"));
});

test("localStorage is the only persistence API used in browser code", () => {
  const files = listFiles(join(WEB, "js"));
  const all = files.map((file) => read(file)).join("\n");
  assert.ok(all.includes("localStorage"));
  assert.ok(!/sessionStorage|indexedDB|document\.cookie/.test(all));
});
