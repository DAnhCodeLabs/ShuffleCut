import { ApplyCancelledError, type LogFileWriter } from "../application/contracts";
import type { AutomationService } from "../application/service";
import type { EditPlan, ProjectContext } from "../domain/models";
import { operationIssue, type OperationIssue, type OperationName } from "./operation-issue";

export type PanelTab = "plan" | "warnings";

export type BusyOperation = Exclude<OperationName, "save-log">;

export type PanelNotice =
  | { readonly type: "info" | "success" | "warning"; readonly title: string; readonly detail: string }
  | { readonly type: "error"; readonly issue: OperationIssue };

export interface PanelState {
  readonly busy?: BusyOperation | undefined;
  readonly context?: ProjectContext | undefined;
  readonly sequenceGuid: string;
  readonly plan?: EditPlan | undefined;
  readonly tab: PanelTab;
  readonly page: number;
  /** Whole rows the panel can show at its current height. */
  readonly pageSize: number;
  readonly confirming: boolean;
  readonly cancelling: boolean;
  readonly progress?: { readonly completed: number; readonly total: number } | undefined;
  readonly notice: PanelNotice;
}

/** Owns every operator interaction. It has no DOM or Premiere dependency. */
export class PanelController {
  private current: PanelState = {
    sequenceGuid: "",
    tab: "plan",
    page: 0,
    pageSize: 8,
    confirming: false,
    cancelling: false,
    notice: { type: "info", title: "Đang khởi động", detail: "Đang đọc Project trong Premiere…" }
  };
  private listener: ((state: PanelState) => void) | undefined;

  public constructor(
    private readonly service: AutomationService,
    private readonly logFile: LogFileWriter
  ) {}

  public get state(): PanelState {
    return this.current;
  }

  public subscribe(listener: (state: PanelState) => void): void {
    this.listener = listener;
    listener(this.current);
  }

  public async refresh(): Promise<void> {
    await this.run("refresh", async () => {
      const context = await this.service.refresh();
      this.update({
        context,
        sequenceGuid: "",
        plan: undefined,
        tab: "plan",
        page: 0,
        notice: context.sequences.length === 0
          ? { type: "warning", title: "Project chưa có Sequence", detail: "Tạo một Sequence trống trong Premiere rồi bấm Đọc lại." }
          : { type: "info", title: "Sẵn sàng", detail: "Chọn một Sequence trống để bắt đầu." }
      });
    });
  }

  public selectSequence(sequenceGuid: string): void {
    if (this.current.busy !== undefined || sequenceGuid === this.current.sequenceGuid) return;
    this.update({
      sequenceGuid,
      plan: undefined,
      tab: "plan",
      page: 0,
      confirming: false,
      notice: sequenceGuid === ""
        ? { type: "info", title: "Chưa chọn Sequence", detail: "Hãy chọn Sequence trống cần ghi." }
        : { type: "info", title: "Sẵn sàng", detail: "Chọn bin nguồn trong Project panel rồi bấm Phân tích." }
    });
  }

  public async analyze(): Promise<void> {
    await this.run("analyze", async () => {
      this.update({ plan: undefined, page: 0, tab: "plan" });
      // The operator can switch bin or project at any time inside Premiere, so the displayed
      // context is re-read immediately before the sources are collected from that same bin.
      const context = await this.service.refresh();
      this.update({ context });
      const { sequenceGuid } = this.current;
      if (!context.sequences.some((sequence) => sequence.guid === sequenceGuid)) {
        this.update({ sequenceGuid: "" });
        throw new Error("Bạn phải chọn một Sequence có trong Project đang mở trước khi phân tích.");
      }
      const plan = await this.service.analyze(sequenceGuid);
      const warnings = warningCount(plan);
      this.update({
        plan,
        notice: {
          type: "info",
          title: `Kế hoạch ${plan.summary.outputCount} đoạn đã sẵn sàng`,
          detail: warnings > 0
            ? `Có ${warnings} cảnh báo, hãy xem trước khi ghi.`
            : "Không có cảnh báo trong dữ liệu nguồn."
        }
      });
    });
  }

  public requestApply(): void {
    if (this.current.busy !== undefined || this.current.plan === undefined) return;
    this.update({ confirming: true });
  }

  public cancelApply(): void {
    this.update({ confirming: false });
  }

  public async confirmApply(): Promise<void> {
    const { plan, confirming } = this.current;
    if (!confirming || plan === undefined) return;
    await this.run("apply", async () => {
      this.update({ progress: { completed: 0, total: plan.chunks.length } });
      try {
        const result = await this.service.apply({
          onProgress: (completed, total) => this.update({ progress: { completed, total } }),
          isCancelled: () => this.current.cancelling
        });
        this.update({
          notice: {
            type: "success",
            title: `Đã ghi ${result.insertedVideoItems} đoạn thành công`,
            detail: "Đã kiểm tra lại toàn bộ Sequence. Hãy tự lưu Project (Ctrl+S)."
          }
        });
      } catch (error) {
        if (!(error instanceof ApplyCancelledError)) throw error;
        this.update({ notice: { type: "warning", title: "Đã hủy ghi", detail: error.message } });
      } finally {
        // A plan is single-use: the target Sequence or its evidence has changed either way.
        this.update({ plan: undefined, page: 0, tab: "plan", progress: undefined, cancelling: false });
      }
    });
  }

  public stopApply(): void {
    if (this.current.busy === "apply") this.update({ cancelling: true });
  }

  public changePage(offset: number): void {
    const last = pageCount(this.current) - 1;
    this.update({ page: Math.min(last, Math.max(0, this.current.page + offset)) });
  }

  public showTab(tab: PanelTab): void {
    if (tab === "warnings" && warningCount(this.current.plan) === 0) return;
    this.update({ tab, page: 0 });
  }

  /** Keeps the first visible row on screen when the panel is resized. */
  public setPageSize(rows: number): void {
    const pageSize = Math.max(1, rows);
    if (pageSize === this.current.pageSize) return;
    const first = this.current.page * this.current.pageSize;
    this.update({ pageSize, page: Math.floor(first / pageSize) });
  }

  public async saveLog(): Promise<void> {
    if (this.current.busy !== undefined) return;
    try {
      const savedName = await this.logFile.save();
      if (savedName !== undefined) {
        this.update({ notice: { type: "success", title: "Đã lưu log", detail: savedName } });
      }
    } catch (error) {
      // A warning, not an error: the plan on screen is still valid and must stay visible.
      const { detail } = operationIssue("save-log", error);
      this.update({ notice: { type: "warning", title: "Không lưu được log", detail } });
    }
  }

  private async run(operation: BusyOperation, action: () => Promise<void>): Promise<void> {
    if (this.current.busy !== undefined) return;
    this.update({ busy: operation, confirming: false });
    try {
      await action();
    } catch (error) {
      this.update({ notice: { type: "error", issue: operationIssue(operation, error) } });
    } finally {
      this.update({ busy: undefined });
    }
  }

  private update(patch: Partial<PanelState>): void {
    this.current = { ...this.current, ...patch };
    this.listener?.(this.current);
  }
}

export function warningCount(plan: EditPlan | undefined): number {
  return (plan?.rejected.length ?? 0) + (plan?.warnings.length ?? 0);
}

export function pageCount({ plan, tab, pageSize }: PanelState): number {
  const rows = tab === "plan" ? plan?.chunks.length ?? 0 : warningCount(plan);
  return Math.max(1, Math.ceil(rows / pageSize));
}
