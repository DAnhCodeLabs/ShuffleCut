import { describe, expect, it } from "vitest";
import { createEditPlan, MAX_PLAN_OUTPUTS } from "../src/domain/planning";
import type { CollectedSources, SequenceSnapshot } from "../src/domain/models";
import { source } from "./helpers";

const sequence: SequenceSnapshot = {
  guid: "sequence-1",
  name: "Edit Target",
  frameRate: { numerator: 30, denominator: 1 },
  itemCount: 0,
  fingerprint: "empty-sequence"
};

function collected(): CollectedSources {
  return {
    projectGuid: "project-1",
    sourceBinId: "bin-1",
    sources: [source("a", 32), source("b", 32), source("c", 12), source("d", 12)],
    rejected: [],
    warnings: [],
    sourceFingerprint: "sources-v1"
  };
}

describe("edit planning", () => {
  it("creates a preview for the explicitly selected empty sequence", () => {
    const plan = createEditPlan(collected(), sequence, 91);
    expect(plan.sequence.guid).toBe("sequence-1");
    expect(plan.seed).toBe(91);
    expect(plan.summary.outputCount).toBe(6);
    expect(plan.digest).toMatch(/^[0-9a-f]{16}$/);
  });

  it("rejects a non-empty sequence before any write", () => {
    expect(() => createEditPlan(collected(), { ...sequence, itemCount: 1 }, 91)).toThrow(/không trống/);
  });

  it("rejects an implausibly large plan before shuffle or transport", () => {
    const oversized: CollectedSources = {
      ...collected(),
      sources: [
        source("sentinel-a", (MAX_PLAN_OUTPUTS / 2 + 1) * 20 + 2),
        source("sentinel-b", (MAX_PLAN_OUTPUTS / 2 + 1) * 20 + 2)
      ]
    };

    expect(() => createEditPlan(oversized, sequence, 91)).toThrow(
      new RegExp(`vượt giới hạn an toàn ${MAX_PLAN_OUTPUTS}.*clip-sentinel-a\\.mp4`, "s")
    );
  });
});
