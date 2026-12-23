export interface RationalFrameRate {
  readonly numerator: number;
  readonly denominator: number;
}

export interface FrameRange {
  readonly start: number;
  readonly endExclusive: number;
}

export interface SourceClipSnapshot {
  readonly parentId: string;
  readonly name: string;
  readonly frameRate: RationalFrameRate;
  readonly durationFrames: number;
  readonly hasAudio: boolean;
  readonly mediaPath: string;
}

export type RejectionReason =
  | "POST_TRIM_TOO_SHORT"
  | "OFFLINE"
  | "NO_VIDEO"
  | "UNSUPPORTED_MEDIA"
  | "UNREADABLE_METADATA";

export interface RejectedSource {
  readonly parentId: string;
  readonly name: string;
  readonly reason: RejectionReason;
  readonly detail: string;
}

export interface ClipChunk {
  readonly id: string;
  readonly parentId: string;
  readonly sourceName: string;
  readonly chunkIndex: number;
  readonly chunkCount: number;
  readonly range: FrameRange;
  readonly durationFrames: number;
  readonly frameRate: RationalFrameRate;
  readonly hasAudio: boolean;
  readonly kind: "WHOLE" | "CHUNK";
}

export interface SequenceSnapshot {
  readonly guid: string;
  readonly name: string;
  readonly frameRate: RationalFrameRate;
  readonly itemCount: number;
  readonly fingerprint: string;
}

export interface ProjectContext {
  readonly projectGuid: string;
  readonly projectName: string;
  readonly projectPath: string;
  readonly sourceBinId: string;
  readonly sourceBinName: string;
  readonly sequences: readonly { readonly guid: string; readonly name: string }[];
}

export interface PlanSummary {
  readonly sourceCount: number;
  readonly rejectedCount: number;
  readonly outputCount: number;
  readonly estimatedSeconds: number;
}

export interface EditPlan {
  readonly runId: string;
  readonly createdAt: string;
  readonly seed: number;
  readonly projectGuid: string;
  readonly sourceBinId: string;
  readonly sequence: SequenceSnapshot;
  readonly sourceFingerprint: string;
  readonly chunks: readonly ClipChunk[];
  readonly rejected: readonly RejectedSource[];
  readonly warnings: readonly string[];
  readonly summary: PlanSummary;
  readonly digest: string;
}

export interface CollectedSources {
  readonly projectGuid: string;
  readonly sourceBinId: string;
  readonly sources: readonly SourceClipSnapshot[];
  readonly rejected: readonly RejectedSource[];
  readonly warnings: readonly string[];
  readonly sourceFingerprint: string;
}

export interface ApplyResult {
  readonly sequenceName: string;
  readonly insertedVideoItems: number;
}

