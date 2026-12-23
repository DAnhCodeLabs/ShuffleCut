import { secondsForFrames } from "../domain/frame-math";
import type { ClipChunk, EditPlan, ProjectContext, RejectionReason } from "../domain/models";
import { pageCount, warningCount, type PanelController, type PanelState } from "./panel-controller";

const ROW_HEIGHT = 26;
const RESIZE_CHECK_MS = 300;
const NAME_ENDING_LENGTH = 9;

const RULES = [
  "1.  Cắt 1 giây ở mỗi đầu clip",
  "2.  Bỏ clip còn dưới 5 giây",
  "3.  Chia clip dài thành đoạn 10–20 giây",
  "4.  Xáo trộn, hai đoạn cùng clip không đứng liền nhau"
];

const REASON_LABELS: Record<RejectionReason, string> = {
  POST_TRIM_TOO_SHORT: "Dưới 5 giây",
  OFFLINE: "Media offline",
  NO_VIDEO: "Không có video",
  UNSUPPORTED_MEDIA: "Không hỗ trợ",
  UNREADABLE_METADATA: "Không đọc được"
};

interface StatusView {
  readonly tone: string;
  readonly title: string;
  readonly detail: string;
}

/** Passive view: one screen, no scrolling. Renders PanelState and forwards DOM events. */
export class AutoSequencePanel {
  private mounted = false;
  private renderedContext: ProjectContext | undefined;
  private renderedList = "";
  private listHeight = 0;

  public constructor(private readonly controller: PanelController) {}

  public mount(): void {
    if (this.mounted) return;
    this.mounted = true;
    onClick("refresh-button", () => void this.controller.refresh());
    onClick("analyze-button", () => void this.controller.analyze());
    onClick("primary-button", () => this.primaryAction());
    onClick("secondary-button", () => this.secondaryAction());
    onClick("previous-button", () => this.controller.changePage(-1));
    onClick("next-button", () => this.controller.changePage(1));
    onClick("plan-tab", () => this.controller.showTab("plan"));
    onClick("warnings-tab", () => this.controller.showTab("warnings"));
    const select = byId<HTMLSelectElement>("sequence-select");
    select.addEventListener("change", () => {
      // Index lookup avoids the documented UXP gaps around <select value>.
      const sequence = this.controller.state.context?.sequences[select.selectedIndex - 1];
      this.controller.selectSequence(sequence?.guid ?? "");
    });
    this.controller.subscribe((state) => this.render(state));
    this.fitRows();
    // Polling the height works in every UXP version; a resize event is not documented there.
    globalThis.setInterval(() => this.fitRows(), RESIZE_CHECK_MS);
    void this.controller.refresh();
  }

  /** Shows exactly as many whole rows as the current panel height allows. */
  private fitRows(): void {
    const height = byId("list").clientHeight;
    if (height === this.listHeight || height <= 0) return;
    this.listHeight = height;
    this.controller.setPageSize(Math.floor(height / ROW_HEIGHT));
  }

  private primaryAction(): void {
    const { busy, confirming } = this.controller.state;
    if (busy === "apply") this.controller.stopApply();
    else if (confirming) void this.controller.confirmApply();
    else this.controller.requestApply();
  }

  private secondaryAction(): void {
    if (this.controller.state.confirming) this.controller.cancelApply();
    else void this.controller.saveLog();
  }

  private render(state: PanelState): void {
    const busy = state.busy !== undefined;
    const applying = state.busy === "apply";
    const sequences = state.context?.sequences ?? [];
    setText("project-name", state.context?.projectName ?? "—");
    setText("bin-name", state.context?.sourceBinName ?? "—");

    const select = byId<HTMLSelectElement>("sequence-select");
    if (this.renderedContext !== state.context || select.options.length === 0) {
      this.renderedContext = state.context;
      renderSequenceOptions(select, sequences);
    }
    select.selectedIndex = sequences.findIndex((sequence) => sequence.guid === state.sequenceGuid) + 1;
    select.disabled = busy || sequences.length === 0;

    const ready = state.plan !== undefined;
    const canAnalyze = !busy && !state.confirming && state.sequenceGuid !== "";
    setButton("refresh-button", !busy);
    setButton("analyze-button", canAnalyze, canAnalyze && !ready);
    setButton("primary-button", applying ? !state.cancelling : !busy && ready, !applying && ready);
    setButton("secondary-button", state.confirming || !busy);
    setText("primary-button", applying ? "Hủy ghi" : state.confirming ? "Ghi ngay" : "Ghi vào Sequence");
    setText("secondary-button", state.confirming ? "Quay lại" : "Lưu log…");

    renderSummary(state.plan);
    this.renderList(state);
    renderStatus(state);
  }

  private renderList(state: PanelState): void {
    const warnings = warningCount(state.plan);
    setText("warnings-tab", warnings > 0 ? `Cảnh báo (${warnings})` : "Cảnh báo");
    setClass("plan-tab", "is-active", state.tab === "plan");
    setClass("warnings-tab", "is-active", state.tab === "warnings");
    setClass("warnings-tab", "is-disabled", warnings === 0);

    const pages = pageCount(state);
    setClass("pager", "is-hidden", pages === 1);
    setText("page-label", `${state.page + 1}/${pages}`);
    setButton("previous-button", state.page > 0);
    setButton("next-button", state.page + 1 < pages);

    const issue = state.busy === undefined && !state.confirming && state.notice.type === "error"
      ? state.notice.issue
      : undefined;
    const key = [state.plan?.runId ?? "", state.tab, state.page, state.pageSize, issue?.detail ?? ""].join("|");
    if (key === this.renderedList) return;
    this.renderedList = key;

    const rows = byId("rows");
    clear(rows);
    const showRows = state.plan !== undefined && issue === undefined;
    setClass("rows", "is-hidden", !showRows);
    setClass("message", "is-hidden", showRows);
    setClass("message", "is-error", issue !== undefined);
    if (!showRows) {
      setText("message-title", issue === undefined ? "Cách ShuffleCut dựng video" : issue.title);
      const body = byId("message-body");
      clear(body);
      const lines = issue === undefined
        ? RULES
        : [issue.detail];
      for (const line of lines) body.appendChild(element("div", "", line));
      if (issue !== undefined) shortenToFit(byId("list"), body.firstChild as HTMLElement);
      return;
    }
    const first = state.page * state.pageSize;
    const entries = state.tab === "plan"
      ? state.plan.chunks.slice(first, first + state.pageSize).map((chunk, index) => planRow(chunk, first + index + 1))
      : warningRows(state.plan).slice(first, first + state.pageSize);
    for (const entry of entries) rows.appendChild(entry);
  }
}

function renderSequenceOptions(select: HTMLSelectElement, sequences: ProjectContext["sequences"]): void {
  clear(select);
  const placeholder = document.createElement("option");
  placeholder.value = "none";
  placeholder.textContent = sequences.length === 0 ? "Chưa có Sequence" : "Chọn Sequence…";
  select.appendChild(placeholder);
  for (const sequence of sequences) {
    const option = document.createElement("option");
    option.value = sequence.guid;
    option.textContent = sequence.name;
    select.appendChild(option);
  }
}

function renderSummary(plan: EditPlan | undefined): void {
  setText("metric-sources", String(plan?.summary.sourceCount ?? 0));
  setText("metric-rejected", String(plan?.summary.rejectedCount ?? 0));
  setText("metric-outputs", String(plan?.summary.outputCount ?? 0));
  setText("metric-duration", formatClock(plan?.summary.estimatedSeconds ?? 0));
}

function planRow(chunk: ClipChunk, position: number): HTMLElement {
  return row(
    String(position),
    chunk.sourceName,
    chunk.kind === "CHUNK" ? `Đoạn ${chunk.chunkIndex + 1}/${chunk.chunkCount}` : "Nguyên clip",
    `${secondsForFrames(chunk.durationFrames, chunk.frameRate).toFixed(1)}s`
  );
}

function warningRows(plan: EditPlan): HTMLElement[] {
  return [
    ...plan.rejected.map((item) => row("", item.name, REASON_LABELS[item.reason], "")),
    ...plan.warnings.map((warning) => row("", warning, "", ""))
  ];
}

function row(order: string, name: string, kind: string, duration: string): HTMLElement {
  const item = element("div", "item");
  if (order !== "") item.appendChild(element("div", "item-order", order));
  // Two spans keep the end of a long file name visible: "Cảnh quay buổi s…g 07.mp4".
  const split = name.length > 2 * NAME_ENDING_LENGTH ? name.length - NAME_ENDING_LENGTH : name.length;
  const label = element("div", "item-name");
  label.setAttribute("title", name);
  label.appendChild(element("div", "item-name-start", name.slice(0, split)));
  if (split < name.length) label.appendChild(element("div", "item-name-end", name.slice(split)));
  item.appendChild(label);
  if (kind !== "") item.appendChild(element("div", "item-kind", kind));
  if (duration !== "") item.appendChild(element("div", "item-duration", duration));
  return item;
}

function renderStatus(state: PanelState): void {
  const status = statusView(state);
  byId("status").className = `status status-${status.tone}`;
  setText("status-title", status.title);
  setText("status-detail", status.detail);
  const { completed = 0, total = 0 } = state.progress ?? {};
  byId("progress-bar").style.width = total === 0 ? "0" : `${Math.round((completed / total) * 100)}%`;
}

function statusView(state: PanelState): StatusView {
  const { notice } = state;
  if (state.busy === "refresh") {
    return { tone: "busy", title: "Đang đọc Project…", detail: "Đọc bin nguồn và danh sách Sequence." };
  }
  if (state.busy === "analyze") {
    return { tone: "busy", title: "Đang phân tích…", detail: "Đọc media, cắt và xáo trộn. Chưa ghi gì vào Sequence." };
  }
  if (state.busy === "apply") {
    if (state.cancelling) return { tone: "busy", title: "Đang dừng và hoàn tác…", detail: "" };
    const { completed = 0, total = 0 } = state.progress ?? {};
    return {
      tone: "busy",
      title: completed < total ? `Đang ghi đoạn ${completed}/${total}…` : "Đang kiểm tra lại…",
      detail: "Không sửa Sequence này và không đóng Premiere cho đến khi xong."
    };
  }
  if (state.confirming && state.plan !== undefined) {
    return {
      tone: "warning",
      title: `Ghi ${state.plan.summary.outputCount} đoạn vào “${state.plan.sequence.name}”?`,
      detail: "Sequence phải trống. Tool không tự lưu Project."
    };
  }
  if (notice.type === "error") {
    return { tone: "error", title: notice.issue.title, detail: notice.issue.recovery };
  }
  return { tone: notice.type, title: notice.title, detail: notice.detail };
}

/** The complete message is always in the log; the screen never scrolls or cuts a line in half. */
function shortenToFit(container: HTMLElement, target: HTMLElement): void {
  const words = target.textContent.split(" ");
  while (container.scrollHeight > container.clientHeight && words.length > 1) {
    words.pop();
    target.textContent = `${words.join(" ")}…`;
  }
}

function formatClock(seconds: number): string {
  const total = Math.round(seconds);
  const minutes = Math.floor(total / 60);
  const rest = String(total % 60).padStart(2, "0");
  if (minutes < 60) return `${minutes}:${rest}`;
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}:${rest}`;
}

function byId<T extends HTMLElement>(id: string): T {
  const found = document.getElementById(id);
  if (found === null) throw new Error(`Thiếu UI element #${id}.`);
  return found as T;
}

function onClick(id: string, handler: () => void): void {
  byId(id).addEventListener("click", handler);
}

function setText(id: string, text: string): void {
  const target = byId(id);
  if (target.textContent !== text) target.textContent = text;
}

function setButton(id: string, enabled: boolean, primary = false): void {
  byId<HTMLButtonElement>(id).disabled = !enabled;
  setClass(id, "is-primary", primary);
}

// UXP does not support the `hidden` attribute, so visibility is a CSS class too.
function setClass(id: string, name: string, present: boolean): void {
  const { classList } = byId(id);
  if (present) classList.add(name);
  else classList.remove(name);
}

function element(tag: string, className: string, text = ""): HTMLElement {
  const created = document.createElement(tag);
  created.className = className;
  created.textContent = text;
  return created;
}

function clear(parent: HTMLElement): void {
  while (parent.firstChild !== null) parent.removeChild(parent.firstChild);
}
