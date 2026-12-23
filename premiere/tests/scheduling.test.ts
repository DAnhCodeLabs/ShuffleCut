import { describe, expect, it } from "vitest";
import { planSourceChunks } from "../src/domain/chunking";
import { constrainedShuffle, validateNoAdjacentParents } from "../src/domain/scheduling";
import { source } from "./helpers";

describe("constrained shuffle", () => {
  it("shuffles the complete pool without adjacent chunks from the same parent", () => {
    const chunks = planSourceChunks([
      source("a", 62),
      source("b", 47),
      source("c", 16),
      source("d", 16),
      source("e", 16)
    ]).chunks;
    const result = constrainedShuffle(chunks, 123456);
    expect(result).toHaveLength(chunks.length);
    expect(new Set(result.map((chunk) => chunk.id))).toEqual(new Set(chunks.map((chunk) => chunk.id)));
    expect(() => validateNoAdjacentParents(result)).not.toThrow();
  });

  it("is deterministic for an internal analyzed seed", () => {
    const chunks = planSourceChunks([source("a", 47), source("b", 47), source("c", 16)]).chunks;
    expect(constrainedShuffle(chunks, 42).map((chunk) => chunk.id)).toEqual(
      constrainedShuffle(chunks, 42).map((chunk) => chunk.id)
    );
  });

  it("spreads split sources over the whole output", () => {
    const singles = Array.from({ length: 100 }, (_, index) => source(`single-${index}`, 12));
    const long = Array.from({ length: 40 }, (_, index) => source(`long-${index}`, 60));
    const chunks = planSourceChunks([...singles, ...long]).chunks;
    const share = (items: readonly { readonly kind: string }[]): number =>
      items.filter((item) => item.kind === "CHUNK").length / items.length;
    let total = 0;
    for (let seed = 0; seed < 20; seed += 1) {
      total += share(constrainedShuffle(chunks, seed).slice(0, Math.floor(chunks.length / 4)));
    }
    expect(Math.abs(total / 20 - share(chunks))).toBeLessThan(0.06);
  });

  it("schedules every feasible mix completely", () => {
    const template = planSourceChunks([source("x", 12)]).chunks[0];
    if (template === undefined) throw new Error("missing template");
    for (let seed = 0; seed < 400; seed += 1) {
      const counts = Array.from({ length: 1 + (seed % 7) }, (_, index) => 1 + ((seed * 31 + index * 17) % 9));
      const pool = counts.flatMap((count, parent) => Array.from({ length: count }, (_, index) => ({
        ...template, id: `${parent}-${index}`, parentId: `p${parent}`
      })));
      if (2 * Math.max(...counts) > pool.length + 1) {
        expect(() => constrainedShuffle(pool, seed)).toThrow(/Không thể xáo trộn/);
        continue;
      }
      const result = constrainedShuffle(pool, seed);
      expect(new Set(result.map((chunk) => chunk.id)).size).toBe(pool.length);
      expect(result).toHaveLength(pool.length);
      expect(() => validateNoAdjacentParents(result)).not.toThrow();
    }
  });

  it("fails before writing when the pigeonhole constraint is impossible", () => {
    expect(() => planSourceChunks([source("dominant", 92), source("other", 12)])).toThrow(/quá nhiều đoạn/);
  });
});
