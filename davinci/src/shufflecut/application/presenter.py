"""Convert domain plans into display-only rows."""

from __future__ import annotations

from collections import Counter

from shufflecut.domain.frame_math import frames_to_seconds_text
from shufflecut.domain.models import ChunkKind, EditPlan

from .contracts import PreviewRow, WarningRow

REASON_LABELS = {
    "POST_TRIM_TOO_SHORT": "Dưới 5 giây",
    "INSUFFICIENT_TRIM_HANDLES": "Dưới 5 giây",
    "MEDIA_OFFLINE": "Media offline",
    "NO_VIDEO_STREAM": "Không có video",
    "STILL_IMAGE": "Ảnh tĩnh",
    "UNSUPPORTED_GENERATED_ITEM": "Không hỗ trợ",
    "METADATA_ERROR": "Không đọc được",
}


def preview_rows(plan: EditPlan) -> tuple[PreviewRow, ...]:
    counts = Counter(chunk.source_id for chunk in plan.ordered_chunks)
    return tuple(
        PreviewRow(
            order=index,
            source_name=chunk.source_name,
            kind=(
                "Đoạn %d/%d" % (chunk.chunk_index + 1, counts[chunk.source_id])
                if chunk.kind == ChunkKind.SPLIT
                else "Nguyên clip"
            ),
            duration=frames_to_seconds_text(chunk.duration_frames, chunk.source_fps, 1) + "s",
        )
        for index, chunk in enumerate(plan.ordered_chunks, 1)
    )


def warning_rows(plan: EditPlan) -> tuple[WarningRow, ...]:
    names = {source.source_id: source.display_name for source in plan.source_snapshots}
    rejected = tuple(
        WarningRow(item.display_name, REASON_LABELS.get(item.reason_code, "Bị loại"))
        for item in plan.rejected_sources
    )
    notes = tuple(
        WarningRow(
            names.get(warning.source_id or "", warning.message),
            "Dùng FPS Timeline" if "FPS_FALLBACK" in warning.message else "Chia thêm đoạn",
        )
        for warning in plan.warnings
    )
    return rejected + notes
