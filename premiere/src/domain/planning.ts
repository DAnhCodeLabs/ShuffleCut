import { planSourceChunks } from "./chunking";
import { digest } from "./hash";
import { secondsForFrames } from "./frame-math";
import type { CollectedSources, EditPlan, SequenceSnapshot } from "./models";
import { constrainedShuffle, validateNoAdjacentParents } from "./scheduling";

export const MAX_PLAN_OUTPUTS = 2_000;

export function automaticSeed(now = Date.now(), entropy = Math.random()): number {
  return ((now & 0xffffffff) ^ Math.floor(entropy * 0xffffffff)) >>> 0;
}

export function createRunId(now = Date.now(), entropy = Math.random()): string {
  return `${now.toString(36)}-${Math.floor(entropy * 0xffffff).toString(36).padStart(5, "0")}`;
}

export function createEditPlan(
  collected: CollectedSources,
  sequence: SequenceSnapshot,
  seed = automaticSeed()
): EditPlan {
  if (sequence.itemCount !== 0) throw new Error("Sequence đích không trống. Tool từ chối ghi đè dữ liệu hiện có.");
  const chunked = planSourceChunks(collected.sources);
  const rejected = [...collected.rejected, ...chunked.rejected];
  if (chunked.chunks.length === 0) throw new Error("Không có clip video hợp lệ sau bước trim và lọc.");
  if (chunked.chunks.length > MAX_PLAN_OUTPUTS) {
    const counts = new Map<string, number>();
    for (const chunk of chunked.chunks) {
      counts.set(chunk.sourceName, (counts.get(chunk.sourceName) ?? 0) + 1);
    }
    const contributors = [...counts.entries()]
      .sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]))
      .slice(0, 3)
      .map(([name, count]) => `“${name}” (${count} đoạn)`)
      .join(", ");
    throw new Error(
      `Kế hoạch tạo ${chunked.chunks.length} đoạn, vượt giới hạn an toàn ${MAX_PLAN_OUTPUTS}. ` +
      `Nguồn đóng góp nhiều nhất: ${contributors}. Hãy kiểm tra duration/loại media của các nguồn này.`
    );
  }
  const chunks = constrainedShuffle(chunked.chunks, seed);
  validateNoAdjacentParents(chunks);
  const runId = createRunId();
  const estimatedSeconds = chunks.reduce(
    (total, chunk) => total + secondsForFrames(chunk.durationFrames, chunk.frameRate),
    0
  );
  const core = {
    runId,
    seed,
    projectGuid: collected.projectGuid,
    sourceBinId: collected.sourceBinId,
    sequence,
    sourceFingerprint: collected.sourceFingerprint,
    chunks,
    rejected,
    warnings: [...collected.warnings, ...chunked.warnings]
  };
  return {
    ...core,
    createdAt: new Date().toISOString(),
    summary: {
      sourceCount: collected.sources.length + collected.rejected.length,
      rejectedCount: rejected.length,
      outputCount: chunks.length,
      estimatedSeconds
    },
    digest: digest(core)
  };
}
