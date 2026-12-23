import { describe, expect, it } from "vitest";
import type { ApplyResult, LogSink, PremiereGateway } from "../src/application/contracts";
import { AutomationService } from "../src/application/service";
import type { CollectedSources, EditPlan, ProjectContext, SequenceSnapshot } from "../src/domain/models";
import { source } from "./helpers";

class MemoryLogger implements LogSink {
  public readonly lines: string[] = [];
  public info(message: string): void { this.lines.push(`INFO ${message}`); }
  public error(message: string): void { this.lines.push(`ERROR ${message}`); }
  public getSessionText(): string { return this.lines.join("\n"); }
}

class FakeGateway implements PremiereGateway {
  public applied: EditPlan | undefined;
  public readonly context: ProjectContext = {
    projectGuid: "project",
    projectName: "Project",
    projectPath: "C:/project/Project.prproj",
    sourceBinId: "bin",
    sourceBinName: "VIDEO",
    sequences: [
      { guid: "sequence-a", name: "A" },
      { guid: "sequence-b", name: "B" }
    ]
  };
  public async getContext(): Promise<ProjectContext> { return this.context; }
  public async collectSources(): Promise<CollectedSources> {
    return {
      projectGuid: "project",
      sourceBinId: "bin",
      sources: [source("a", 32), source("b", 32), source("c", 12)],
      rejected: [],
      warnings: [],
      sourceFingerprint: "fingerprint"
    };
  }
  public async inspectSequence(sequenceGuid: string): Promise<SequenceSnapshot> {
    return {
      guid: sequenceGuid,
      name: sequenceGuid === "sequence-b" ? "B" : "A",
      frameRate: { numerator: 30, denominator: 1 },
      itemCount: 0,
      fingerprint: `empty-${sequenceGuid}`
    };
  }
  public async applyPlan(plan: EditPlan): Promise<ApplyResult> {
    this.applied = plan;
    return { sequenceName: plan.sequence.name, insertedVideoItems: plan.chunks.length };
  }
}

describe("automation service", () => {
  it("requires explicit sequence selection", async () => {
    const service = new AutomationService(new FakeGateway(), new MemoryLogger());
    await service.refresh();
    await expect(service.analyze("")).rejects.toThrow(/phải chọn/);
  });

  it("applies exactly the immutable plan produced for the selected sequence", async () => {
    const gateway = new FakeGateway();
    const service = new AutomationService(gateway, new MemoryLogger());
    await service.refresh();
    const plan = await service.analyze("sequence-b");
    const result = await service.apply();
    expect(plan.sequence.name).toBe("B");
    expect(gateway.applied).toBe(plan);
    expect(result.insertedVideoItems).toBe(plan.chunks.length);
    await expect(service.apply()).rejects.toThrow(/không còn hợp lệ/);
  });
});
