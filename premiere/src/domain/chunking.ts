import { framesForSeconds } from "./frame-math";
import type { ClipChunk, RejectedSource, SourceClipSnapshot } from "./models";

export interface ChunkingResult {
  readonly chunks: readonly ClipChunk[];
  readonly rejected: readonly RejectedSource[];
  readonly warnings: readonly string[];
}

interface SourcePlan {
  readonly source: SourceClipSnapshot;
  readonly start: number;
  readonly usable: number;
  currentParts: number;
  readonly maximumParts: number;
  wasSplit: boolean;
}

function allocateBalanced(totalFrames: number, parts: number): readonly number[] {
  const base = Math.floor(totalFrames / parts);
  const remainder = totalFrames % parts;
  return Array.from({ length: parts }, (_, index) => base + (index < remainder ? 1 : 0));
}

function createSourcePlan(source: SourceClipSnapshot, usable: number, start: number): SourcePlan {
  const minFrames = framesForSeconds(10, source.frameRate);
  const maxFrames = framesForSeconds(20, source.frameRate);
  if (usable < maxFrames) {
    return { source, start, usable, currentParts: 1, maximumParts: 1, wasSplit: false };
  }
  if (usable === maxFrames) {
    return { source, start, usable, currentParts: 2, maximumParts: 2, wasSplit: true };
  }
  const currentParts = Math.ceil(usable / maxFrames);
  const maximumParts = Math.floor(usable / minFrames);
  if (currentParts > maximumParts) {
    throw new Error(`Không thể chia ${source.name} thành đoạn 10–20 giây.`);
  }
  return { source, start, usable, currentParts, maximumParts, wasSplit: true };
}

function rebalanceForAdjacency(plans: SourcePlan[]): string[] {
  const warnings: string[] = [];
  while (plans.length > 0) {
    const counts = new Map<string, number>();
    for (const plan of plans) {
      counts.set(plan.source.parentId, (counts.get(plan.source.parentId) ?? 0) + plan.currentParts);
    }
    const ranked = [...counts.entries()].sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]));
    const dominant = ranked[0];
    if (dominant === undefined) return warnings;
    const total = ranked.reduce((sum, entry) => sum + entry[1], 0);
    if (dominant[1] <= total - dominant[1] + 1) return warnings;
    const candidates = plans
      .filter((plan) => plan.source.parentId !== dominant[0] && plan.currentParts < plan.maximumParts)
      .sort((left, right) =>
        right.usable / right.currentParts - left.usable / left.currentParts ||
        (right.maximumParts - right.currentParts) - (left.maximumParts - left.currentParts) ||
        left.source.parentId.localeCompare(right.source.parentId)
      );
    const selected = candidates[0];
    if (selected === undefined) {
      throw new Error("Không thể xáo trộn: một clip gốc chiếm quá nhiều đoạn để tránh đứng liền nhau.");
    }
    selected.currentParts += 1;
    selected.wasSplit = true;
    warnings.push(`Đã tăng số đoạn của “${selected.source.name}” để bảo đảm các đoạn cùng clip gốc không đứng liền nhau.`);
  }
  return warnings;
}

export function planSourceChunks(sources: readonly SourceClipSnapshot[]): ChunkingResult {
  const plans: SourcePlan[] = [];
  const rejected: RejectedSource[] = [];

  for (const source of sources) {
    const trim = framesForSeconds(1, source.frameRate);
    const usable = source.durationFrames - trim * 2;
    const minimumKept = framesForSeconds(5, source.frameRate);
    if (usable < minimumKept) {
      rejected.push({
        parentId: source.parentId,
        name: source.name,
        reason: "POST_TRIM_TOO_SHORT",
        detail: "Thời lượng sau khi trim hai đầu nhỏ hơn 5 giây."
      });
      continue;
    }

    plans.push(createSourcePlan(source, usable, trim));
  }

  const warnings = rebalanceForAdjacency(plans);
  const chunks: ClipChunk[] = [];
  for (const plan of plans) {
    const sizes = allocateBalanced(plan.usable, plan.currentParts);
    let start = plan.start;
    sizes.forEach((size, chunkIndex) => {
      const endExclusive = start + size;
      chunks.push({
        id: `${plan.source.parentId}:${chunkIndex}:${start}-${endExclusive}`,
        parentId: plan.source.parentId,
        sourceName: plan.source.name,
        chunkIndex,
        chunkCount: plan.currentParts,
        range: { start, endExclusive },
        durationFrames: size,
        frameRate: plan.source.frameRate,
        hasAudio: plan.source.hasAudio,
        kind: plan.wasSplit ? "CHUNK" : "WHOLE"
      });
      start = endExclusive;
    });
  }

  return { chunks, rejected, warnings };
}
