import { describe, expect, it } from "vitest";
import { planSourceChunks } from "../src/domain/chunking";
import { secondsForFrames } from "../src/domain/frame-math";
import { source } from "./helpers";

describe("trim-first chunking", () => {
  it("rejects a clip when the post-trim duration is below five seconds", () => {
    const result = planSourceChunks([source("short", 6.9)]);
    expect(result.chunks).toHaveLength(0);
    expect(result.rejected[0]?.reason).toBe("POST_TRIM_TOO_SHORT");
  });

  it("splits exactly twenty usable seconds into two balanced chunks", () => {
    const result = planSourceChunks([source("exact", 22), source("separator", 12)]);
    const exact = result.chunks.filter((chunk) => chunk.parentId === "exact");
    expect(exact).toHaveLength(2);
    expect(exact.map((chunk) => secondsForFrames(chunk.durationFrames, chunk.frameRate))).toEqual([10, 10]);
    expect(exact[0]?.range.start).toBe(30);
    expect(exact[1]?.range.endExclusive).toBe(630);
  });

  it("implements the agreed 10 input to 12 output business example", () => {
    const inputs = [
      source("reject", 6),
      source("long-a", 32),
      source("long-b", 32),
      source("long-c", 32),
      ...Array.from({ length: 6 }, (_, index) => source(`whole-${index}`, 12))
    ];
    const result = planSourceChunks(inputs);
    expect(result.rejected).toHaveLength(1);
    expect(result.chunks).toHaveLength(12);
    expect(new Set(result.chunks.map((chunk) => chunk.id)).size).toBe(12);
  });

  it("covers every usable source frame exactly once", () => {
    const input = source("coverage", 62);
    const result = planSourceChunks([input, source("separator-a", 12), source("separator-b", 12)]);
    const coverage = result.chunks.filter((chunk) => chunk.parentId === "coverage");
    expect(coverage).toHaveLength(3);
    expect(coverage[0]?.range.start).toBe(30);
    expect(coverage[coverage.length - 1]?.range.endExclusive).toBe(input.durationFrames - 30);
    for (let index = 1; index < coverage.length; index += 1) {
      expect(coverage[index]?.range.start).toBe(coverage[index - 1]?.range.endExclusive);
    }
  });

  it("rebalances another splittable source when required by the hard adjacency rule", () => {
    const result = planSourceChunks([source("dominant", 102), source("separator", 42)]);
    expect(result.chunks.filter((chunk) => chunk.parentId === "separator")).toHaveLength(4);
    expect(result.warnings).toHaveLength(2);
  });
});
