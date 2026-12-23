import { describe, expect, it } from "vitest";
import { ApplyCancelledError } from "../src/application/contracts";
import type { ApplyControl, ApplyResult, LogSink, PremiereGateway } from "../src/application/contracts";
import { AutomationService } from "../src/application/service";
import type { CollectedSources, EditPlan, ProjectContext, SequenceSnapshot } from "../src/domain/models";
import { operationIssue } from "../src/presentation/operation-issue";
import { PanelController, type PanelState } from "../src/presentation/panel-controller";
import { source } from "./helpers";

class QuietLogger implements LogSink {
  public info(): void {}
  public error(): void {}
  public getSessionText(): string { return ""; }
}

class FakeGateway implements PremiereGateway {
  public context: ProjectContext = {
    projectGuid: "project",
    projectName: "Project",
    projectPath: "C:/project/Project.prproj",
    sourceBinId: "bin",
    sourceBinName: "VIDEO",
    sequences: [{ guid: "sequence-a", name: "A" }, { guid: "sequence-b", name: "B" }]
  };
  public applyCalls = 0;
  public applyError: Error | undefined;
  public async getContext(): Promise<ProjectContext> { return this.context; }
  public async collectSources(): Promise<CollectedSources> {
    return {
      projectGuid: "project",
      sourceBinId: this.context.sourceBinId,
      sources: [source("a", 60), source("b", 60), source("c", 60), source("short", 3)],
      rejected: [],
      warnings: [],
      sourceFingerprint: "fingerprint"
    };
  }
  public async inspectSequence(guid: string): Promise<SequenceSnapshot> {
    return { guid, name: guid, frameRate: { numerator: 30, denominator: 1 }, itemCount: 0, fingerprint: guid };
  }
  public async applyPlan(plan: EditPlan, control?: ApplyControl): Promise<ApplyResult> {
    this.applyCalls += 1;
    if (this.applyError !== undefined) throw this.applyError;
    plan.chunks.forEach((_, index) => control?.onProgress?.(index + 1, plan.chunks.length));
    return { sequenceName: plan.sequence.name, insertedVideoItems: plan.chunks.length };
  }
}

function setup(): { gateway: FakeGateway; controller: PanelController; history: PanelState[] } {
  const gateway = new FakeGateway();
  const controller = new PanelController(
    new AutomationService(gateway, new QuietLogger()),
    { save: async () => undefined }
  );
  const history: PanelState[] = [];
  controller.subscribe((state) => history.push(state));
  return { gateway, controller, history };
}

describe("panel controller", () => {
  it("requires an explicit Sequence and never preselects one", async () => {
    const { controller } = setup();
    await controller.refresh();
    expect(controller.state.sequenceGuid).toBe("");
    await controller.analyze();
    expect(controller.state.plan).toBeUndefined();
    expect(controller.state.notice).toMatchObject({ type: "error", issue: { code: "SEQUENCE_REQUIRED" } });
    expect(controller.state.busy).toBeUndefined();
  });

  it("writes only after confirmation, reports progress and consumes the plan", async () => {
    const { gateway, controller, history } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-b");
    await controller.analyze();
    const outputs = controller.state.plan?.chunks.length ?? 0;
    expect(outputs).toBeGreaterThan(8);
    expect(controller.state.notice).toMatchObject({ type: "info", detail: expect.stringContaining("1 cảnh báo") as string });

    await controller.confirmApply();
    expect(gateway.applyCalls).toBe(0);
    controller.requestApply();
    controller.cancelApply();
    await controller.confirmApply();
    expect(gateway.applyCalls).toBe(0);

    controller.requestApply();
    await Promise.all([controller.confirmApply(), controller.confirmApply()]);
    expect(gateway.applyCalls).toBe(1);
    expect(history.some((state) => state.progress?.completed === outputs)).toBe(true);
    expect(controller.state).toMatchObject({ plan: undefined, progress: undefined, notice: { type: "success" } });
  });

  it("re-reads the selected bin and drops a Sequence that no longer exists before analysis", async () => {
    const { gateway, controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    gateway.context = { ...gateway.context, sourceBinId: "bin-2", sourceBinName: "KHÁC" };
    await controller.analyze();
    expect(controller.state.context?.sourceBinName).toBe("KHÁC");
    expect(controller.state.plan?.sourceBinId).toBe("bin-2");

    gateway.context = { ...gateway.context, sequences: [{ guid: "sequence-b", name: "B" }] };
    await controller.analyze();
    expect(controller.state).toMatchObject({ sequenceGuid: "", plan: undefined });
  });

  it("invalidates the plan and pending confirmation when another Sequence is selected", async () => {
    const { controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    await controller.analyze();
    controller.requestApply();
    controller.selectSequence("sequence-b");
    expect(controller.state).toMatchObject({ plan: undefined, confirming: false });
  });

  it("blocks other commands while busy and keeps paging inside the plan", async () => {
    const { controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    const running = controller.analyze();
    controller.selectSequence("sequence-b");
    controller.requestApply();
    expect(controller.state).toMatchObject({ busy: "analyze", sequenceGuid: "sequence-a", confirming: false });
    await running;
    controller.changePage(-1);
    expect(controller.state.page).toBe(0);
    controller.changePage(100);
    expect(controller.state.page).toBe(Math.ceil((controller.state.plan?.chunks.length ?? 0) / 8) - 1);
  });

  it("stops a running write and reports it as cancelled, not failed", async () => {
    const { gateway, controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    controller.stopApply();
    expect(controller.state.cancelling).toBe(false);
    await controller.analyze();
    gateway.applyPlan = async (_plan, control) => {
      expect(control?.isCancelled?.()).toBe(false);
      controller.stopApply();
      expect(control?.isCancelled?.()).toBe(true);
      throw new ApplyCancelledError("Đã dừng ghi theo yêu cầu.");
    };
    controller.requestApply();
    await controller.confirmApply();
    expect(controller.state).toMatchObject({
      busy: undefined, cancelling: false, plan: undefined, notice: { type: "warning", title: "Đã hủy ghi" }
    });
  });

  it("pages by the rows that fit and keeps the first visible row when resized", async () => {
    const { controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    await controller.analyze();
    controller.setPageSize(4);
    controller.changePage(1);
    controller.setPageSize(3);
    expect(controller.state).toMatchObject({ pageSize: 3, page: 1 });
    controller.setPageSize(0);
    expect(controller.state.pageSize).toBe(1);

    controller.showTab("warnings");
    expect(controller.state).toMatchObject({ tab: "warnings", page: 0 });
    controller.changePage(5);
    expect(controller.state.page).toBe(0);
    controller.selectSequence("sequence-b");
    expect(controller.state.tab).toBe("plan");
    controller.showTab("warnings");
    expect(controller.state.tab).toBe("plan");
  });

  it("requires a new analysis after a failed write", async () => {
    const { gateway, controller } = setup();
    await controller.refresh();
    controller.selectSequence("sequence-a");
    await controller.analyze();
    gateway.applyError = new Error("Phát hiện gap. Không thể tự hoàn tác; hãy dùng Undo trong Premiere ngay lập tức.");
    controller.requestApply();
    await controller.confirmApply();
    expect(controller.state).toMatchObject({
      plan: undefined,
      busy: undefined,
      notice: { type: "error", issue: { code: "ROLLBACK_FAILED" } }
    });
  });
});

describe("operation issues", () => {
  it.each([
    ["Hãy mở một Premiere project trước khi dùng tool.", "PROJECT_REQUIRED"],
    ["Sequence đích không trống. Tool từ chối ghi đè dữ liệu hiện có.", "SEQUENCE_NOT_EMPTY_OR_STALE"],
    ["Bin nguồn hoặc metadata clip đã thay đổi. Hãy phân tích lại.", "PLAN_STALE"],
    ["Premiere chưa nạp xong media: còn 2 clip offline.", "MEDIA_NOT_READY"],
    ["Chỉ tìm thấy 0/1 Project Item. Hãy phân tích lại. Sequence đã được hoàn tác về trạng thái trống.", "APPLY_ROLLED_BACK"],
    ["Kế hoạch tạo 5000 đoạn, vượt giới hạn an toàn 2000.", "PLAN_TOO_LARGE"],
    ["lỗi lạ", "UNEXPECTED_ERROR"]
  ])("classifies %s", (message, code) => {
    expect(operationIssue("analyze", new Error(message))).toMatchObject({ code, detail: message });
  });
});
