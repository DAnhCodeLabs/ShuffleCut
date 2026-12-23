export type OperationName = "refresh" | "analyze" | "apply" | "save-log";

export interface OperationIssue {
  readonly code: string;
  readonly title: string;
  readonly detail: string;
  readonly recovery: string;
  readonly operation: OperationName;
}

type IssueTemplate = Pick<OperationIssue, "code" | "title" | "recovery">;

export function operationIssue(operation: OperationName, error: unknown): OperationIssue {
  const message = (error instanceof Error ? error.message : String(error)).trim();
  const detail = message.length > 0 ? message : "Tác vụ không hoàn tất và không trả về nội dung lỗi.";
  return { ...classify(detail), detail, operation };
}

function classify(message: string): IssueTemplate {
  const text = message.toLowerCase();
  if (text.includes("không thể tự hoàn tác")) {
    return issue("ROLLBACK_FAILED", "Cần Undo trong Premiere ngay", "Bấm Ctrl+Z trong Premiere đến khi Sequence trống lại. Không lưu Project trước khi hoàn tác xong.");
  }
  if (text.includes("đã được hoàn tác; giữ nguyên")) {
    return issue("APPLY_ROLLED_BACK_PARTIAL", "Ghi không thành công, đã hoàn tác", "Các clip không do tool tạo vẫn còn. Chọn một Sequence trống rồi phân tích lại.");
  }
  if (text.includes("đã được hoàn tác")) {
    return issue("APPLY_ROLLED_BACK", "Ghi không thành công, đã hoàn tác", "Sequence đã trống lại. Đọc chi tiết hoặc lưu log, rồi phân tích lại trước khi ghi.");
  }
  if (text.includes("hãy mở một premiere project")) {
    return issue("PROJECT_REQUIRED", "Chưa mở Project", "Mở Project cần xử lý rồi bấm Đọc lại.");
  }
  if (text.includes("phải chọn") || text.includes("sequence đã chọn không còn")) {
    return issue("SEQUENCE_REQUIRED", "Chưa chọn Sequence đích", "Chọn một Sequence trống rồi phân tích lại.");
  }
  if (text.includes("sequence đích") && (text.includes("không trống") || text.includes("đã thay đổi"))) {
    return issue("SEQUENCE_NOT_EMPTY_OR_STALE", "Sequence không còn hợp lệ", "Chọn một Sequence trống rồi phân tích lại.");
  }
  if (text.includes("chưa nạp xong media") || text.includes("danh sách nguồn vẫn thay đổi")) {
    return issue("MEDIA_NOT_READY", "Media chưa sẵn sàng", "Đợi Premiere tải media xong hoặc relink clip, sau đó phân tích lại.");
  }
  if (text.includes("vượt giới hạn an toàn")) {
    return issue("PLAN_TOO_LARGE", "Kế hoạch vượt giới hạn an toàn", "Kiểm tra clip có loại media hoặc thời lượng bất thường rồi phân tích lại.");
  }
  if (text.includes("không phản hồi")) {
    return issue("OPERATION_TIMEOUT", "Premiere phản hồi quá chậm", "Đợi Premiere ổn định rồi thử lại. Không bấm liên tục.");
  }
  if (text.includes("đã thay đổi") || text.includes("phân tích lại")) {
    return issue("PLAN_STALE", "Kế hoạch đã cũ", "Bấm Phân tích để tạo kế hoạch mới.");
  }
  return issue("UNEXPECTED_ERROR", "Không thể hoàn tất tác vụ", "Lưu log để xem chẩn đoán đầy đủ, rồi thử lại khi Premiere đã ổn định.");
}

function issue(code: string, title: string, recovery: string): IssueTemplate {
  return { code, title, recovery };
}
