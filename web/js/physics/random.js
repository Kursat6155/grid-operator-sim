// Small seeded random number generator. Pure functions, used only for
// reproducible storm schedules and any stochastic level options.

export function mixSeed(seed, ...tags) {
  let h = (Number(seed) >>> 0) ^ 0x9e3779b9;
  for (const tag of tags) {
    h ^= Number(tag) >>> 0;
    h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
    h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
    h ^= h >>> 16;
  }
  return h >>> 0;
}

export class SeededRandom {
  constructor(seed) {
    this.state = (Number(seed) >>> 0) || 0x6d2b79f5;
  }

  next() {
    let t = (this.state += 0x6d2b79f5);
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }

  uniform() {
    return this.next();
  }

  range(low, high) {
    return low + (high - low) * this.next();
  }

  int(n) {
    return Math.floor(this.next() * n);
  }

  pick(items) {
    return items[Math.floor(this.next() * items.length)];
  }

  exponential(mean) {
    const u = Math.min(Math.max(this.next(), 1e-12), 1 - 1e-12);
    return -mean * Math.log(1 - u);
  }

  shuffle(items) {
    const out = items.slice();
    for (let i = out.length - 1; i > 0; i -= 1) {
      const j = this.int(i + 1);
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }
}

export function makeRng(seed, ...tags) {
  return new SeededRandom(mixSeed(seed, ...tags));
}
