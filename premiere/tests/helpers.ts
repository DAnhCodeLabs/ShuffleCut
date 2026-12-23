import type { RationalFrameRate, SourceClipSnapshot } from "../src/domain/models";

export const FPS_30: RationalFrameRate = { numerator: 30, denominator: 1 };

export function source(
  id: string,
  seconds: number,
  frameRate: RationalFrameRate = FPS_30
): SourceClipSnapshot {
  return {
    parentId: id,
    name: `clip-${id}.mp4`,
    frameRate,
    durationFrames: Math.round((seconds * frameRate.numerator) / frameRate.denominator),
    hasAudio: true,
    mediaPath: `C:/media/${id}.mp4`
  };
}
