import { createEditPlan } from "../domain/planning";
import type { EditPlan, ProjectContext } from "../domain/models";
import type { ApplyControl, ApplyResult, LogSink, PremiereGateway, RunState } from "./contracts";

export class AutomationService {
  private context: ProjectContext | undefined;
  private plan: EditPlan | undefined;
  private runState: RunState = "BOOTSTRAPPING";

  public constructor(
    private readonly gateway: PremiereGateway,
    private readonly logger: LogSink
  ) {}

  public get state(): RunState {
    return this.runState;
  }

  public get currentPlan(): EditPlan | undefined {
    return this.plan;
  }

  public async refresh(): Promise<ProjectContext> {
    this.plan = undefined;
    try {
      this.context = await this.gateway.getContext();
      this.runState = "READY";
      this.logger.info("Premiere context refreshed", {
        project: this.context.projectName,
        sourceBin: this.context.sourceBinName,
        sequenceCount: this.context.sequences.length
      });
      return this.context;
    } catch (error) {
      this.runState = "FAILED";
      this.logger.error("Refresh failed", error);
      throw error;
    }
  }

  public async analyze(sequenceGuid: string): Promise<EditPlan> {
    if (!sequenceGuid) throw new Error("Bạn phải chọn một Sequence trước khi phân tích.");
    if (this.runState === "ANALYZING" || this.runState === "APPLYING") {
      throw new Error("Tool đang thực hiện một tác vụ khác.");
    }
    this.runState = "ANALYZING";
    this.plan = undefined;
    try {
      const [collected, sequence] = await Promise.all([
        this.gateway.collectSources(),
        this.gateway.inspectSequence(sequenceGuid)
      ]);
      const plan = createEditPlan(collected, sequence);
      this.plan = plan;
      this.runState = "PLAN_READY";
      this.logger.info("Analysis completed", {
        runId: plan.runId,
        sourceCount: plan.summary.sourceCount,
        rejectedCount: plan.summary.rejectedCount,
        outputCount: plan.summary.outputCount,
        rejectionReasons: rejectionReasonCounts(plan.rejected),
        rejected: plan.rejected.map(({ name, reason, detail }) => ({ name, reason, detail })),
        planDigest: plan.digest,
        sequence: plan.sequence.name
      });
      return plan;
    } catch (error) {
      this.runState = "FAILED";
      this.logger.error("Analysis failed", error, { sequenceGuid });
      throw error;
    }
  }

  public async apply(control?: ApplyControl): Promise<ApplyResult> {
    if (this.runState !== "PLAN_READY" || this.plan === undefined) {
      throw new Error("Kế hoạch không còn hợp lệ. Hãy phân tích lại trước khi ghi.");
    }
    const plan = this.plan;
    this.runState = "APPLYING";
    try {
      const result = await this.gateway.applyPlan(plan, control);
      this.runState = "SUCCESS";
      this.logger.info("Apply completed", {
        runId: plan.runId,
        sequence: result.sequenceName,
        insertedVideoItems: result.insertedVideoItems
      });
      return result;
    } catch (error) {
      this.runState = "FAILED";
      this.logger.error("Apply failed", error, { runId: plan.runId, planDigest: plan.digest });
      throw error;
    }
  }
}

function rejectionReasonCounts(rejected: EditPlan["rejected"]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const item of rejected) counts[item.reason] = (counts[item.reason] ?? 0) + 1;
  return counts;
}
