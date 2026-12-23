import type { ClipChunk } from "./models";

const CANDIDATES = 16;

function prng(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state += 0x6d2b79f5;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4_294_967_296;
  };
}

function shuffleInPlace<T>(items: T[], random: () => number): void {
  for (let index = items.length - 1; index > 0; index -= 1) {
    const other = Math.floor(random() * (index + 1));
    [items[index], items[other]] = [items[other] as T, items[index] as T];
  }
}

function countParents(chunks: readonly ClipChunk[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const chunk of chunks) counts.set(chunk.parentId, (counts.get(chunk.parentId) ?? 0) + 1);
  return counts;
}

export function assertScheduleFeasible(chunks: readonly ClipChunk[]): void {
  let maximum = 0;
  for (const count of countParents(chunks).values()) maximum = Math.max(maximum, count);
  if (maximum > chunks.length - maximum + 1) {
    throw new Error("Không thể xáo trộn: một clip gốc chiếm quá nhiều đoạn để tránh đứng liền nhau.");
  }
}

/**
 * Draws parents uniformly from all remaining chunks, never repeating one. Every remaining chunk
 * has the same chance to come next, so split sources spread over the whole output instead of
 * being consumed first. A parent holding more than half of what is left must alternate with the
 * others until the end; that is the only case where the draw is constrained.
 */
function parentOrder(counts: ReadonlyMap<string, number>, random: () => number): string[] {
  const remaining = new Map(counts);
  const pool: string[] = [];
  const parentsPerCount = new Map<number, number>();
  let largest = 0;
  for (const [parent, count] of counts) {
    for (let index = 0; index < count; index += 1) pool.push(parent);
    parentsPerCount.set(count, (parentsPerCount.get(count) ?? 0) + 1);
    largest = Math.max(largest, count);
  }
  const order: string[] = [];
  while (pool.length > 0) {
    while (largest > 0 && (parentsPerCount.get(largest) ?? 0) === 0) largest -= 1;
    if (2 * largest > pool.length) {
      const dominant = [...remaining].find(([, count]) => count === largest)?.[0];
      const others = pool.filter((parent) => parent !== dominant);
      if (dominant === undefined || order.at(-1) === dominant || largest !== others.length + 1) {
        throw new Error("Bộ lập lịch không tìm được thứ tự hợp lệ.");
      }
      shuffleInPlace(others, random);
      for (const other of others) order.push(dominant, other);
      order.push(dominant);
      return order;
    }
    // At most half of the pool can be the previous parent, so this ends quickly.
    let index: number;
    do index = Math.floor(random() * pool.length); while (pool[index] === order.at(-1));
    const parent = pool[index] as string;
    pool[index] = pool[pool.length - 1] as string;
    pool.pop();
    const count = remaining.get(parent) ?? 0;
    parentsPerCount.set(count, (parentsPerCount.get(count) ?? 0) - 1);
    parentsPerCount.set(count - 1, (parentsPerCount.get(count - 1) ?? 0) + 1);
    remaining.set(parent, count - 1);
    order.push(parent);
  }
  return order;
}

/** Lower is better: near repeats of one parent cost more than distant ones. */
function clustering(order: readonly string[]): number {
  const last = new Map<string, number>();
  let cost = 0;
  for (const [index, parent] of order.entries()) {
    const previous = last.get(parent);
    if (previous !== undefined) cost += 1 / (index - previous);
    last.set(parent, index);
  }
  return cost;
}

export function constrainedShuffle(chunks: readonly ClipChunk[], seed: number): readonly ClipChunk[] {
  assertScheduleFeasible(chunks);
  const random = prng(seed);
  const counts = countParents(chunks);
  let best: string[] = [];
  let bestCost = Number.POSITIVE_INFINITY;
  for (let attempt = 0; attempt < CANDIDATES; attempt += 1) {
    const candidate = parentOrder(counts, random);
    const cost = clustering(candidate);
    if (cost < bestCost) {
      best = candidate;
      bestCost = cost;
    }
  }
  const buckets = new Map<string, ClipChunk[]>();
  for (const chunk of chunks) {
    const bucket = buckets.get(chunk.parentId);
    if (bucket === undefined) buckets.set(chunk.parentId, [chunk]);
    else bucket.push(chunk);
  }
  for (const bucket of buckets.values()) shuffleInPlace(bucket, random);
  return best.map((parent) => {
    const chunk = buckets.get(parent)?.pop();
    if (chunk === undefined) throw new Error("Bucket xáo trộn rỗng ngoài dự kiến.");
    return chunk;
  });
}

export function validateNoAdjacentParents(chunks: readonly ClipChunk[]): void {
  for (let index = 1; index < chunks.length; index += 1) {
    if (chunks[index - 1]?.parentId === chunks[index]?.parentId) {
      throw new Error(`Hai đoạn cùng parent đứng liền nhau tại vị trí ${index} và ${index + 1}.`);
    }
  }
}
