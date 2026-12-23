import type {
  ApplyResult,
  CollectedSources,
  EditPlan,
  ProjectContext,
  SequenceSnapshot
} from "../domain/models";

export type { ApplyResult };

export interface ApplyControl {
  /** Called after each output has been written and read back from the Sequence. */
  readonly onProgress?: (completed: number, total: number) => void;
  /** Checked before each output; true stops the write and rolls it back. */
  readonly isCancelled?: () => boolean;
}

/** The operator stopped the write and everything it created was removed. */
export class ApplyCancelledError extends Error {}

export interface PremiereGateway {
  getContext(): Promise<ProjectContext>;
  collectSources(): Promise<CollectedSources>;
  inspectSequence(sequenceGuid: string): Promise<SequenceSnapshot>;
  applyPlan(plan: EditPlan, control?: ApplyControl): Promise<ApplyResult>;
}

export interface LogSink {
  info(message: string, data?: Readonly<Record<string, unknown>>): void;
  error(message: string, error?: unknown, data?: Readonly<Record<string, unknown>>): void;
  getSessionText(): string;
}

export interface LogFileWriter {
  /** Resolves to the saved file name, or undefined when the operator cancels. */
  save(): Promise<string | undefined>;
}

export type RunState =
  | "BOOTSTRAPPING"
  | "READY"
  | "ANALYZING"
  | "PLAN_READY"
  | "APPLYING"
  | "SUCCESS"
  | "FAILED";
