import type {
  AudioClipTrackItem,
  CompoundAction,
  FolderItem,
  premierepro,
  Project,
  ProjectItem,
  Sequence,
  TickTime,
  VideoClipTrackItem
} from "@adobe/premierepro";
import {
  ApplyCancelledError,
  type ApplyControl,
  type ApplyResult,
  type LogSink,
  type PremiereGateway
} from "../application/contracts";
import { frameRateValue, rationalizeFrameRate, roundTicksToFrames } from "../domain/frame-math";
import { digest } from "../domain/hash";
import type {
  ClipChunk,
  CollectedSources,
  EditPlan,
  ProjectContext,
  RejectedSource,
  SequenceSnapshot,
  SourceClipSnapshot
} from "../domain/models";

const ALL_TRACK_ITEM_TYPES = [1, 2, 3, 4] as const;
const GENERATED_SUBCLIP_PREFIX = "__TP_";
const HOST_READ_TIMEOUT_MS = 10_000;
const SOURCE_SCAN_MAX_ATTEMPTS = 20;
const SOURCE_SCAN_INTERVAL_MS = 1_000;
const TRACK_ITEM_READ_MAX_ATTEMPTS = 20;
const TRACK_ITEM_READ_INTERVAL_MS = 50;
const STILL_IMAGE_EXTENSIONS = new Set([
  ".bmp", ".cin", ".dng", ".dpx", ".exr", ".gif", ".heic", ".heif",
  ".jpe", ".jpeg", ".jpg", ".png", ".psd", ".rle", ".tga", ".tif", ".tiff", ".webp"
]);

type SourceScan = CollectedSources & { readonly sourceBinName: string };
type Pause = (milliseconds: number) => Promise<void>;
type ClipTrackItem = VideoClipTrackItem | AudioClipTrackItem;

interface LocatedSegment {
  readonly project: Project;
  readonly sequence: Sequence;
  readonly video: VideoClipTrackItem;
  readonly audio: readonly AudioClipTrackItem[];
  readonly videoCounts: readonly number[];
  readonly audioCounts: readonly number[];
}

interface TrackItemState {
  readonly projectItemId: string;
  readonly projectItemName: string;
  readonly projectItemMediaPath?: string;
  readonly start: TickTime;
  readonly end: TickTime;
  readonly duration: TickTime;
  readonly inPoint: TickTime;
  readonly outPoint: TickTime;
}

interface SourceEvidence {
  readonly parentId: string;
  readonly name: string;
  readonly mediaPath: string;
}

interface TrackInventory {
  readonly video: string[];
  readonly audio: string[];
  videoCounts: readonly number[];
  audioCounts: readonly number[];
}

interface RollbackResult {
  readonly clean: boolean;
  readonly foreignItems: number;
}

interface ObservedTrackItem<T extends ClipTrackItem> {
  readonly item: T;
  readonly state: TrackItemState;
  readonly signature: string;
}

interface ValidatedSegment {
  readonly video: TrackItemState;
  readonly audio: readonly TrackItemState[];
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export class PremiereBackend implements PremiereGateway {
  private lastStableSourceFingerprint: string | undefined;

  public constructor(
    private readonly app: premierepro,
    private readonly logger: LogSink,
    private readonly pause: Pause = wait
  ) {}

  public async getContext(): Promise<ProjectContext> {
    this.logger.info("Premiere context read started");
    const project = await this.activeProject();
    const sourceBinItem = await this.readHost(
      "Project.getInsertionBin",
      () => project.getInsertionBin()
    );
    const sourceBin = this.app.FolderItem.cast(sourceBinItem);
    const sequences = await this.readHost(
      "Project.getSequences",
      () => project.getSequences()
    );
    const context = {
      projectGuid: project.guid.toString(),
      projectName: project.name,
      projectPath: project.path,
      sourceBinId: this.app.ProjectItem.cast(sourceBin).getId(),
      sourceBinName: sourceBin.name,
      sequences: sequences
        .map((sequence) => ({ guid: sequence.guid.toString(), name: sequence.name }))
        .sort((left, right) => left.name.localeCompare(right.name))
    };
    this.logger.info("Premiere context read completed", {
      project: context.projectName,
      sourceBin: context.sourceBinName,
      sequenceCount: context.sequences.length
    });
    return context;
  }

  public async collectSources(): Promise<CollectedSources> {
    let previous: SourceScan | undefined;
    let latest: SourceScan | undefined;
    for (let attempt = 1; attempt <= SOURCE_SCAN_MAX_ATTEMPTS; attempt += 1) {
      latest = await this.collectSourcesPass();
      const volatile = latest.rejected.filter(
        (item) => item.reason === "OFFLINE" || item.reason === "UNREADABLE_METADATA"
      );
      const reasonCounts = rejectionReasonCounts(latest.rejected);
      this.logger.info("Source readiness scan", {
        attempt,
        projectGuid: latest.projectGuid,
        sourceBin: latest.sourceBinName,
        sourceCount: latest.sources.length,
        rejectedCount: latest.rejected.length,
        volatileCount: volatile.length,
        rejectionReasons: reasonCounts,
        sourceFingerprint: latest.sourceFingerprint
      });

      const matchesAccepted = latest.sourceFingerprint === this.lastStableSourceFingerprint;
      const matchesPrevious = latest.sourceFingerprint === previous?.sourceFingerprint;
      if (volatile.length === 0 && (matchesAccepted || matchesPrevious)) {
        this.lastStableSourceFingerprint = latest.sourceFingerprint;
        this.logger.info("Sources collected", {
          projectGuid: latest.projectGuid,
          sourceBin: latest.sourceBinName,
          sourceCount: latest.sources.length,
          rejectedCount: latest.rejected.length,
          rejectionReasons: reasonCounts,
          sourceFingerprint: latest.sourceFingerprint,
          readinessAttempts: attempt
        });
        return latest;
      }

      previous = latest;
      if (attempt < SOURCE_SCAN_MAX_ATTEMPTS) await this.pause(SOURCE_SCAN_INTERVAL_MS);
    }

    if (latest === undefined) throw new Error("Không đọc được danh sách nguồn từ Premiere.");
    const volatile = latest.rejected.filter(
      (item) => item.reason === "OFFLINE" || item.reason === "UNREADABLE_METADATA"
    );
    if (volatile.length > 0) {
      const examples = volatile.slice(0, 3).map((item) => `“${item.name}”`).join(", ");
      throw new Error(
        `Premiere chưa nạp xong media: còn ${volatile.length} clip offline hoặc chưa đọc được metadata` +
        `${examples.length > 0 ? ` (${examples})` : ""}. Hãy đợi Premiere ổn định hoặc relink media rồi phân tích lại.`
      );
    }
    throw new Error("Danh sách nguồn vẫn thay đổi giữa các lượt quét. Hãy đợi Premiere ổn định rồi phân tích lại.");
  }

  private async collectSourcesPass(): Promise<SourceScan> {
    const project = await this.activeProject();
    const sourceBin = this.app.FolderItem.cast(await project.getInsertionBin());
    const projectGuid = project.guid.toString();
    const sourceBinId = this.app.ProjectItem.cast(sourceBin).getId();
    const items = await this.walkFolder(sourceBin);
    const sources: SourceClipSnapshot[] = [];
    const rejected: RejectedSource[] = [];

    for (const item of items) {
      if (item.type === this.app.ProjectItem.TYPE_BIN || item.type === this.app.ProjectItem.TYPE_ROOT) continue;
      if (item.name.startsWith(GENERATED_SUBCLIP_PREFIX)) continue;
      try {
        const clip = this.app.ClipProjectItem.cast(item);
        const itemId = this.app.ProjectItem.cast(clip).getId();
        if (await clip.isSequence()) continue;
        if (await clip.isOffline()) {
          rejected.push({ parentId: itemId, name: clip.name, reason: "OFFLINE", detail: "Media đang offline." });
          continue;
        }
        if (await clip.isMergedClip() || await clip.isMulticamClip()) {
          rejected.push({
            parentId: itemId,
            name: clip.name,
            reason: "UNSUPPORTED_MEDIA",
            detail: "Merged clip và multicam clip chưa được hỗ trợ an toàn."
          });
          continue;
        }
        const video = await clip.getComponentChain(this.app.Constants.MediaType.VIDEO);
        if (video === null) {
          rejected.push({ parentId: itemId, name: clip.name, reason: "NO_VIDEO", detail: "Project Item không có video stream." });
          continue;
        }
        const mediaPath = await clip.getMediaFilePath();
        if (isStillImagePath(mediaPath)) {
          rejected.push({
            parentId: itemId,
            name: clip.name,
            reason: "UNSUPPORTED_MEDIA",
            detail: "Ảnh tĩnh không thuộc tập video nguồn và không được chia thành các đoạn 10–20 giây."
          });
          continue;
        }
        const audio = await clip.getComponentChain(this.app.Constants.MediaType.AUDIO);
        const interpretation = await clip.getFootageInterpretation();
        const fpsValue = interpretation.getFrameRate();
        const frameRate = rationalizeFrameRate(fpsValue);
        const nativeRate = this.app.FrameRate.createWithValue(fpsValue);
        const media = await clip.getMedia();
        const duration = media.getDuration();
        const durationFrames = roundTicksToFrames(duration.ticks, nativeRate.ticksPerFrame);
        const snapshot: SourceClipSnapshot = {
          parentId: itemId,
          name: clip.name,
          frameRate,
          durationFrames,
          hasAudio: audio !== null,
          mediaPath
        };
        sources.push(snapshot);
      } catch (error) {
        const fallbackId = safeProjectItemId(item);
        rejected.push({
          parentId: fallbackId,
          name: item.name,
          reason: "UNREADABLE_METADATA",
          detail: errorMessage(error)
        });
      }
    }

    sources.sort((left, right) => left.parentId.localeCompare(right.parentId));
    rejected.sort((left, right) => left.parentId.localeCompare(right.parentId));
    const sourceFingerprint = digest({
      projectGuid,
      sourceBinId,
      sources: sources.map(sourceFingerprintRecord),
      rejected: rejected.map(({ parentId, reason }) => ({ parentId, reason }))
    });
    return {
      projectGuid,
      sourceBinId,
      sourceBinName: sourceBin.name,
      sources,
      rejected,
      warnings: [],
      sourceFingerprint
    };
  }

  public async inspectSequence(sequenceGuid: string): Promise<SequenceSnapshot> {
    const project = await this.activeProject();
    const sequence = await this.findSequence(project, sequenceGuid);
    const settings = await sequence.getSettings();
    const rate = settings.getVideoFrameRate();
    const frameRate = rationalizeFrameRate(rate.value);
    const itemCount = await this.countAllSequenceItems(sequence);
    const snapshotCore = {
      guid: sequence.guid.toString(),
      name: sequence.name,
      frameRate,
      itemCount
    };
    return { ...snapshotCore, fingerprint: digest(snapshotCore) };
  }

  public async applyPlan(plan: EditPlan, control: ApplyControl = {}): Promise<ApplyResult> {
    const project = await this.activeProject();
    if (project.guid.toString() !== plan.projectGuid) throw new Error("Project đã thay đổi. Hãy phân tích lại.");
    const currentSources = await this.collectSources();
    const currentSequence = await this.inspectSequence(plan.sequence.guid);
    if (currentSources.sourceBinId !== plan.sourceBinId || currentSources.sourceFingerprint !== plan.sourceFingerprint) {
      throw new Error("Bin nguồn hoặc metadata clip đã thay đổi. Hãy phân tích lại.");
    }
    if (currentSequence.fingerprint !== plan.sequence.fingerprint || currentSequence.itemCount !== 0) {
      throw new Error("Sequence đích đã thay đổi hoặc không còn trống. Hãy phân tích lại.");
    }

    const sourceEvidence = new Map<string, SourceEvidence>();
    try {
      await this.insertOriginalClips(plan, control, sourceEvidence);
      await this.validateOutput(plan.sequence.guid, plan, sourceEvidence);
    } catch (error) {
      const { clean, foreignItems } = await this.rollbackSafely(plan.sequence.guid, sourceEvidence);
      if (!clean) {
        throw new Error(
          `${errorMessage(error)} Không thể tự hoàn tác; hãy dùng Undo trong Premiere ngay lập tức.`,
          { cause: error }
        );
      }
      const message = `${errorMessage(error)} ${foreignItems === 0
        ? "Sequence đã được hoàn tác về trạng thái trống."
        : `Các đoạn tool vừa ghi đã được hoàn tác; giữ nguyên ${foreignItems} clip khác trong Sequence.`}`;
      throw error instanceof ApplyCancelledError
        ? new ApplyCancelledError(message)
        : new Error(message, { cause: error });
    }
    return { sequenceName: plan.sequence.name, insertedVideoItems: plan.chunks.length };
  }

  private async activeProject(): Promise<Project> {
    const project = (await this.readHost(
      "Project.getActiveProject",
      () => this.app.Project.getActiveProject()
    )) as Project | null | undefined;
    if (project === undefined || project === null) throw new Error("Hãy mở một Premiere project trước khi dùng tool.");
    return project;
  }

  private async readHost<T>(operation: string, read: () => Promise<T>): Promise<T> {
    this.logger.info("Premiere API call started", { operation });
    return new Promise<T>((resolve, reject) => {
      const timeout = globalThis.setTimeout(() => {
        const message = `${operation} không phản hồi sau ${HOST_READ_TIMEOUT_MS / 1000} giây. ` +
          "Hãy bảo đảm Premiere đã mở project, sau đó bấm Đọc lại.";
        this.logger.error("Premiere API call timed out", new Error(message), { operation });
        reject(new Error(message));
      }, HOST_READ_TIMEOUT_MS);
      Promise.resolve()
        .then(read)
        .then((value) => {
          globalThis.clearTimeout(timeout);
          this.logger.info("Premiere API call completed", { operation });
          resolve(value);
        })
        .catch((error: unknown) => {
          globalThis.clearTimeout(timeout);
          this.logger.error("Premiere API call failed", error, { operation });
          reject(error instanceof Error ? error : new Error(String(error)));
        });
    });
  }

  private async findSequence(project: Project, sequenceGuid: string): Promise<Sequence> {
    const sequences = await project.getSequences();
    const sequence = sequences.find((candidate) => candidate.guid.toString() === sequenceGuid);
    if (sequence === undefined) throw new Error("Sequence đã chọn không còn tồn tại trong project.");
    return sequence;
  }

  private async walkFolder(folder: FolderItem): Promise<ProjectItem[]> {
    const result: ProjectItem[] = [];
    for (const item of await folder.getItems()) {
      result.push(item);
      if (item.type === this.app.ProjectItem.TYPE_BIN) {
        result.push(...(await this.walkFolder(this.app.FolderItem.cast(item))));
      }
    }
    return result;
  }

  private async countAllSequenceItems(sequence: Sequence): Promise<number> {
    let total = 0;
    const videoCount = await sequence.getVideoTrackCount();
    for (let index = 0; index < videoCount; index += 1) {
      const track = await sequence.getVideoTrack(index);
      for (const type of ALL_TRACK_ITEM_TYPES) total += track.getTrackItems(type, false).length;
    }
    const audioCount = await sequence.getAudioTrackCount();
    for (let index = 0; index < audioCount; index += 1) {
      const track = await sequence.getAudioTrack(index);
      for (const type of ALL_TRACK_ITEM_TYPES) total += track.getTrackItems(type, false).length;
    }
    const captionCount = await sequence.getCaptionTrackCount();
    for (let index = 0; index < captionCount; index += 1) {
      const track = await sequence.getCaptionTrack(index);
      for (const type of ALL_TRACK_ITEM_TYPES) total += track.getTrackItems(type, false).length;
    }
    return total;
  }

  private async insertOriginalClips(
    plan: EditPlan,
    control: ApplyControl,
    sourceEvidence: Map<string, SourceEvidence>
  ): Promise<void> {
    this.logger.info("Original-source Sequence build started", {
      runId: plan.runId,
      sequence: plan.sequence.name,
      outputCount: plan.chunks.length
    });
    const identifiers = new Set(plan.chunks.map((chunk) => chunk.parentId));
    const resolved = await this.resolveProjectItems(plan.sourceBinId, identifiers);
    for (const [parentId, item] of resolved.items) {
      sourceEvidence.set(parentId, await this.readSourceEvidence(item));
    }
    const inventory: TrackInventory = { video: [], audio: [], videoCounts: [], audioCounts: [] };
    let destinationTicks = "0";
    for (const [index, chunk] of plan.chunks.entries()) {
      if (control.isCancelled?.() === true) throw new ApplyCancelledError("Đã dừng ghi theo yêu cầu.");
      const evidence = sourceEvidence.get(chunk.parentId);
      if (evidence === undefined) throw new Error(`Thiếu định danh nguồn cho “${chunk.sourceName}”.`);
      destinationTicks = await this.insertOriginalChunk(plan, chunk, index, destinationTicks, inventory, evidence);
      control.onProgress?.(index + 1, plan.chunks.length);
    }
    this.logger.info("Original-source Sequence build completed", {
      runId: plan.runId,
      sequence: plan.sequence.name,
      outputCount: plan.chunks.length,
      endTicks: destinationTicks
    });
  }

  private async insertOriginalChunk(
    plan: EditPlan,
    chunk: ClipChunk,
    outputIndex: number,
    destinationTicks: string,
    inventory: TrackInventory,
    sourceEvidence: SourceEvidence
  ): Promise<string> {
    const { project, items } = await this.resolveProjectItems(
      plan.sourceBinId,
      new Set([chunk.parentId])
    );
    const source = items.get(chunk.parentId);
    if (source === undefined) throw new Error(`Không tìm thấy clip gốc “${chunk.sourceName}”.`);
    const sequence = await this.findSequence(project, plan.sequence.guid);
    const destination = this.app.TickTime.createWithTicks(destinationTicks);
    const inserted = this.lockedTransaction(project, "ShuffleCut: insert original source", (compound) => {
      const editor = this.app.SequenceEditor.getEditor(sequence);
      const action = editor.createInsertProjectItemAction(source, destination, 0, 0, false);
      if (!compound.addAction(action)) {
        throw new Error(`Không thể chèn clip gốc “${chunk.sourceName}”.`);
      }
    });
    if (!inserted) throw new Error(`Premiere từ chối chèn clip gốc “${chunk.sourceName}”.`);

    const located = await this.locateAddedSegment(
      plan.sequence.guid,
      chunk,
      outputIndex + 1,
      inventory,
      destinationTicks
    );
    const sourceRate = this.app.FrameRate.createWithValue(frameRateValue(chunk.frameRate));
    const sequenceRate = await located.sequence.getSettings().then((settings) => settings.getVideoFrameRate());
    const inPoint = this.app.TickTime.createWithFrameAndFrameRate(chunk.range.start, sourceRate);
    const plannedOutPoint = this.app.TickTime.createWithFrameAndFrameRate(chunk.range.endExclusive, sourceRate);
    // Premiere snaps insert destinations to the Sequence frame grid. If a mixed-FPS source
    // retains a subframe duration, inserting the next item can split the preceding TrackItem.
    // Conform the source Out by less than one Sequence frame so Move preserves a frame-aligned
    // duration without using SetStart/SetEnd (which reset source boundaries in the real host).
    const conformedDuration = plannedOutPoint.subtract(inPoint).alignToNearestFrame(sequenceRate);
    const effectiveOutPoint = inPoint.add(conformedDuration);
    const timelineEnd = destination.add(conformedDuration);
    const sourceToleranceFrames = Math.max(1, Math.ceil(sourceRate.value / sequenceRate.value));
    const sourceTolerance = this.app.TickTime.createWithFrameAndFrameRate(sourceToleranceFrames, sourceRate);
    if (timelineEnd.ticks === destination.ticks) {
      throw new Error(`Đoạn ${outputIndex + 1} của “${chunk.sourceName}” có duration timeline bằng 0.`);
    }

    const sourceTrimmed = this.lockedTransaction(located.project, "ShuffleCut: trim original source bounds", (compound) => {
      for (const item of [located.video, ...located.audio]) {
        for (const action of [item.createSetInPointAction(inPoint), item.createSetOutPointAction(effectiveOutPoint)]) {
          if (!compound.addAction(action)) {
            throw new Error(`Không thể đặt source In/Out của “${chunk.sourceName}”.`);
          }
        }
      }
    });
    if (!sourceTrimmed) throw new Error(`Premiere từ chối source In/Out của “${chunk.sourceName}”.`);

    // Premiere can invalidate or recalculate TrackItem wrappers after source-boundary edits.
    // Re-acquire the just-inserted items, then move their timeline interval without calling
    // createSetStartAction/createSetEndAction. The real host treats those setters as trim edits
    // and can reset the source In/Out that was just applied.
    const bounded = await this.locateAddedSegment(
      plan.sequence.guid,
      chunk,
      outputIndex + 1,
      inventory,
      destinationTicks
    );
    const boundedItems = [bounded.video, ...bounded.audio];
    const boundedStates = await Promise.all(
      boundedItems.map((item) => readTrackItemState(item, this.app))
    );
    const moveDeltas = boundedStates.map((state) =>
      (BigInt(destination.ticks) - BigInt(state.start.ticks)).toString()
    );
    const moved = this.lockedTransaction(bounded.project, "ShuffleCut: move original source", (compound) => {
      for (const [itemIndex, item] of boundedItems.entries()) {
        const deltaTicks = moveDeltas[itemIndex];
        if (deltaTicks === undefined) {
          throw new Error(`Thiếu timeline delta của “${chunk.sourceName}”.`);
        }
        const delta = this.app.TickTime.createWithTicks(deltaTicks);
        if (!compound.addAction(item.createMoveAction(delta))) {
          throw new Error(`Không thể di chuyển clip gốc “${chunk.sourceName}”.`);
        }
      }
    });
    if (!moved) throw new Error(`Premiere từ chối di chuyển clip gốc “${chunk.sourceName}”.`);

    const refreshed = await this.locateAddedSegment(
      plan.sequence.guid,
      chunk,
      outputIndex + 1,
      inventory,
      destinationTicks
    );
    const actual = await this.validateSegment(
      refreshed,
      chunk,
      sourceEvidence,
      outputIndex,
      destination,
      timelineEnd,
      inPoint,
      plannedOutPoint,
      sourceTolerance
    );
    inventory.video.push(trackItemSignature(actual.video));
    inventory.audio.push(...actual.audio.map(trackItemSignature));
    inventory.videoCounts = refreshed.videoCounts;
    inventory.audioCounts = refreshed.audioCounts;
    this.logger.info("Original source chunk written", {
      runId: plan.runId,
      outputIndex: outputIndex + 1,
      parentId: chunk.parentId,
      source: chunk.sourceName,
      plannedInFrame: chunk.range.start,
      plannedOutExclusive: chunk.range.endExclusive,
      timelineStartTicks: destinationTicks,
      timelineEndTicks: actual.video.end.ticks,
      actualInTicks: actual.video.inPoint.ticks,
      actualOutTicks: actual.video.outPoint.ticks,
      timelineDurationTicks: actual.video.duration.ticks,
      audioTrackItems: refreshed.audio.length
    });
    return actual.video.end.ticks;
  }

  private async locateAddedSegment(
    sequenceGuid: string,
    chunk: ClipChunk,
    expectedVideoCount: number,
    inventory: TrackInventory,
    destinationTicks: string
  ): Promise<LocatedSegment> {
    let lastDiagnostic: Readonly<Record<string, unknown>> = {};
    for (let attempt = 1; attempt <= TRACK_ITEM_READ_MAX_ATTEMPTS; attempt += 1) {
      try {
        const project = await this.activeProject();
        const sequence = await this.findSequence(project, sequenceGuid);
        const [videoTracks, audioTracks] = await Promise.all([
          this.videoClipsByTrack(sequence),
          this.audioClipsByTrack(sequence)
        ]);
        const videoCount = totalLength(videoTracks);
        const [addedVideo, addedAudio] = await Promise.all([
          this.findAdded(videoTracks, inventory.videoCounts, inventory.video, destinationTicks),
          this.findAdded(audioTracks, inventory.audioCounts, inventory.audio, destinationTicks)
        ]);
        lastDiagnostic = {
          attempt,
          outputIndex: expectedVideoCount,
          source: chunk.sourceName,
          expectedParentId: chunk.parentId,
          requestedStartTicks: destinationTicks,
          expectedVideoCount,
          actualVideoCount: videoCount,
          addedVideoCount: addedVideo.length,
          addedAudioCount: addedAudio.length,
          videoCandidates: addedVideo.map(({ state }) => trackItemDiagnostic(state))
        };

        const videoReady = videoCount === expectedVideoCount && addedVideo.length === 1;
        const audioReady = chunk.hasAudio ? addedAudio.length > 0 : addedAudio.length === 0;
        if (videoReady && audioReady) {
          if (attempt > 1) this.logger.info("TrackItem became stable after insert", lastDiagnostic);
          const video = addedVideo[0];
          if (video === undefined) throw new Error("Không tìm thấy video TrackItem vừa chèn.");
          return {
            project,
            sequence,
            video: video.item,
            audio: addedAudio.map(({ item }) => item),
            videoCounts: videoTracks.map((items) => items.length),
            audioCounts: audioTracks.map((items) => items.length)
          };
        }

        const impossibleCount = videoCount > expectedVideoCount || addedVideo.length > 1 ||
          (!chunk.hasAudio && addedAudio.length > 0);
        if (impossibleCount) break;
      } catch (error) {
        lastDiagnostic = {
          attempt,
          outputIndex: expectedVideoCount,
          source: chunk.sourceName,
          requestedStartTicks: destinationTicks,
          readError: errorMessage(error)
        };
      }
      if (attempt < TRACK_ITEM_READ_MAX_ATTEMPTS) await this.pause(TRACK_ITEM_READ_INTERVAL_MS);
    }
    this.logger.error("TrackItem locate failed", undefined, lastDiagnostic);
    throw new Error(
      `Không định vị được duy nhất TrackItem mới tại output ${expectedVideoCount}. ` +
      `Premiere chưa trả về trạng thái ổn định hoặc có thay đổi ngoài kế hoạch.`
    );
  }

  /**
   * Outputs are only ever inserted after the last one, so new items are the tail of each track.
   * Reading just the tail keeps the cost per output constant. If the host returns another order,
   * every item is compared instead; validateOutput always re-reads the complete Sequence.
   */
  private async findAdded<T extends ClipTrackItem>(
    tracks: readonly (readonly T[])[],
    knownCounts: readonly number[],
    knownSignatures: readonly string[],
    destinationTicks: string
  ): Promise<Array<ObservedTrackItem<T>>> {
    const tail = await observeTrackItems(
      tracks.flatMap((items, index) => items.slice(knownCounts[index] ?? 0)),
      this.app
    );
    const destination = BigInt(destinationTicks);
    const tailIsNew = totalLength(tracks) === knownSignatures.length + tail.length &&
      tail.every(({ state }) => BigInt(state.start.ticks) >= destination);
    if (tailIsNew) return tail;
    return addedTrackItems(await observeTrackItems(tracks.flat(), this.app), knownSignatures);
  }

  private async validateSegment(
    segment: LocatedSegment,
    chunk: ClipChunk,
    sourceEvidence: SourceEvidence,
    outputIndex: number,
    expectedStart: TickTime,
    expectedEnd: TickTime,
    expectedIn: TickTime,
    expectedOut: TickTime,
    sourceTolerance: TickTime
  ): Promise<ValidatedSegment> {
    const video = await readTrackItemState(segment.video, this.app);
    validateTrackItemState(
      video,
      chunk,
      sourceEvidence,
      outputIndex,
      expectedStart,
      expectedEnd,
      expectedIn,
      expectedOut,
      sourceTolerance
    );
    const audioStates: TrackItemState[] = [];
    for (const audioItem of segment.audio) {
      const audio = await readTrackItemState(audioItem, this.app);
      validateTrackItemState(
        audio,
        chunk,
        sourceEvidence,
        outputIndex,
        expectedStart,
        expectedEnd,
        expectedIn,
        expectedOut,
        sourceTolerance
      );
      audioStates.push(audio);
    }
    return { video, audio: audioStates };
  }

  private async validateOutput(
    sequenceGuid: string,
    plan: EditPlan,
    sourceEvidence: ReadonlyMap<string, SourceEvidence>
  ): Promise<void> {
    const project = await this.activeProject();
    const sequence = await this.findSequence(project, sequenceGuid);
    const items = await this.allVideoClips(sequence);
    if (items.length !== plan.chunks.length) {
      throw new Error(`Post-build validation: expected ${plan.chunks.length} video items, actual ${items.length}.`);
    }
    const sorted = await sortVideoItemsByStart(items);
    const sequenceRate = await sequence.getSettings().then((settings) => settings.getVideoFrameRate());
    const sequenceFrame = this.app.TickTime.createWithFrameAndFrameRate(1, sequenceRate);
    const audioStates = await Promise.all(
      (await this.allAudioClips(sequence)).map((item) => readTrackItemState(item, this.app))
    );
    const audioByStart = groupByStart(audioStates);
    const videoStates: TrackItemState[] = [];
    let previousEndTicks = "0";
    for (let index = 0; index < sorted.length; index += 1) {
      const item = sorted[index];
      const chunk = plan.chunks[index];
      if (item === undefined || chunk === undefined) throw new Error("Post-build validation index mismatch.");
      const state = await readTrackItemState(item, this.app);
      const evidence = sourceEvidence.get(chunk.parentId);
      if (evidence === undefined || !matchesSource(state, evidence)) {
        throw new Error(
          `Sai clip gốc tại output ${index + 1}: expected ${chunk.parentId}, actual ${state.projectItemId}.`
        );
      }
      if (state.start.ticks !== previousEndTicks) {
        throw new Error(
          `Phát hiện gap/overlap tại output ${index + 1}: previousEnd=${previousEndTicks}, start=${state.start.ticks}.`
        );
      }
      assertIntervalConsistency(state, index);
      const sourceRate = this.app.FrameRate.createWithValue(frameRateValue(chunk.frameRate));
      const expectedIn = this.app.TickTime.createWithFrameAndFrameRate(chunk.range.start, sourceRate);
      const expectedOut = this.app.TickTime.createWithFrameAndFrameRate(chunk.range.endExclusive, sourceRate);
      const sourceToleranceFrames = Math.max(1, Math.ceil(sourceRate.value / sequenceRate.value));
      const sourceTolerance = this.app.TickTime.createWithFrameAndFrameRate(sourceToleranceFrames, sourceRate);
      assertSourceBoundary(state, expectedIn, expectedOut, sourceTolerance, index);
      assertDurationConform(state, expectedIn, expectedOut, sequenceFrame, index);
      const matchingAudio = (audioByStart.get(state.start.ticks) ?? []).filter(
        (audio) => matchesSource(audio, evidence)
      );
      if (chunk.hasAudio && matchingAudio.length === 0) {
        throw new Error(`Thiếu audio đồng bộ tại output ${index + 1}.`);
      }
      if (!chunk.hasAudio && matchingAudio.length > 0) {
        throw new Error(`Có audio ngoài kế hoạch tại output ${index + 1}.`);
      }
      for (const audio of matchingAudio) {
        if (audio.end.ticks !== state.end.ticks) {
          throw new Error(`Audio/video lệch end tại output ${index + 1}.`);
        }
        assertIntervalConsistency(audio, index);
        assertSourceBoundary(audio, expectedIn, expectedOut, sourceTolerance, index);
        assertDurationConform(audio, expectedIn, expectedOut, sequenceFrame, index);
      }
      videoStates.push(state);
      previousEndTicks = state.end.ticks;
    }
    const videoByStart = groupByStart(videoStates);
    for (const audio of audioStates) {
      const belongsToVideo = (videoByStart.get(audio.start.ticks) ?? []).some(
        (video) => sameTrackItemSource(video, audio) && video.end.ticks === audio.end.ticks
      );
      if (!belongsToVideo) throw new Error(`Phát hiện Audio TrackItem không khớp video: ${audio.projectItemName}.`);
    }
    this.logger.info("Post-build validation passed", {
      runId: plan.runId,
      outputCount: sorted.length,
      sequence: sequence.name,
      exactContinuity: true,
      originalProjectItems: true
    });
  }

  private async allVideoClips(sequence: Sequence): Promise<VideoClipTrackItem[]> {
    return (await this.videoClipsByTrack(sequence)).flat();
  }

  private async allAudioClips(sequence: Sequence): Promise<AudioClipTrackItem[]> {
    return (await this.audioClipsByTrack(sequence)).flat();
  }

  private async videoClipsByTrack(sequence: Sequence): Promise<VideoClipTrackItem[][]> {
    const tracks: VideoClipTrackItem[][] = [];
    const count = await sequence.getVideoTrackCount();
    for (let index = 0; index < count; index += 1) {
      const track = await sequence.getVideoTrack(index);
      tracks.push(track.getTrackItems(this.app.Constants.TrackItemType.CLIP, false));
    }
    return tracks;
  }

  private async audioClipsByTrack(sequence: Sequence): Promise<AudioClipTrackItem[][]> {
    const tracks: AudioClipTrackItem[][] = [];
    const count = await sequence.getAudioTrackCount();
    for (let index = 0; index < count; index += 1) {
      const track = await sequence.getAudioTrack(index);
      tracks.push(track.getTrackItems(this.app.Constants.TrackItemType.CLIP, false));
    }
    return tracks;
  }

  /** A rollback failure must never replace the error that caused it. */
  private async rollbackSafely(
    sequenceGuid: string,
    sourceEvidence: ReadonlyMap<string, SourceEvidence>
  ): Promise<RollbackResult> {
    try {
      const result = await this.rollbackSequence(sequenceGuid, sourceEvidence);
      this.logger.info("Rollback finished", { ...result });
      return result;
    } catch (error) {
      this.logger.error("Rollback failed", error, { sequenceGuid });
      return { clean: false, foreignItems: 0 };
    }
  }

  private async rollbackSequence(
    sequenceGuid: string,
    sourceEvidence: ReadonlyMap<string, SourceEvidence>
  ): Promise<RollbackResult> {
    const project = await this.activeProject();
    const sequence = await this.findSequence(project, sequenceGuid);
    const observed = await observeTrackItems<ClipTrackItem>(
      [...(await this.allVideoClips(sequence)), ...(await this.allAudioClips(sequence))],
      this.app
    );
    // The Sequence was empty when the run began. Clips from other sources were added by the
    // operator while the tool was writing and must survive.
    const evidence = [...sourceEvidence.values()];
    const created = observed.filter(({ state }) => evidence.some((source) => matchesSource(state, source)));
    const foreignItems = observed.length - created.length;
    if (created.length === 0) return { clean: true, foreignItems };
    const transaction = { selectionCreated: false, committed: false };
    project.lockedAccess(() => {
      const editor = this.app.SequenceEditor.getEditor(sequence);
      transaction.selectionCreated = this.app.TrackItemSelection.createEmptySelection((selection) => {
        for (const { item } of created) selection.addItem(item, true);
        transaction.committed = project.executeTransaction((compound) => {
          compound.addAction(
            editor.createRemoveItemsAction(selection, false, this.app.Constants.MediaType.ANY, true)
          );
        }, "ShuffleCut: rollback failed build");
      });
    });
    if (!transaction.selectionCreated || !transaction.committed) return { clean: false, foreignItems };
    const remaining = (await this.allVideoClips(sequence)).length + (await this.allAudioClips(sequence)).length;
    return { clean: remaining === foreignItems, foreignItems };
  }

  /** Finds the analyzed bin by ID, so selecting another bin while writing has no effect. */
  private async sourceBin(project: Project, sourceBinId: string): Promise<FolderItem> {
    const selected = this.app.FolderItem.cast(await project.getInsertionBin());
    if (this.app.ProjectItem.cast(selected).getId() === sourceBinId) return selected;
    const pending: FolderItem[] = [await project.getRootItem()];
    for (let folder = pending.pop(); folder !== undefined; folder = pending.pop()) {
      if (this.app.ProjectItem.cast(folder).getId() === sourceBinId) return folder;
      for (const item of await folder.getItems()) {
        if (item.type === this.app.ProjectItem.TYPE_BIN) pending.push(this.app.FolderItem.cast(item));
      }
    }
    throw new Error("Bin nguồn đã phân tích không còn trong Project. Hãy phân tích lại.");
  }

  private async resolveProjectItems(
    sourceBinId: string,
    identifiers: ReadonlySet<string>
  ): Promise<{ project: Project; items: Map<string, ProjectItem> }> {
    const project = await this.activeProject();
    const items = new Map<string, ProjectItem>();
    const pending: FolderItem[] = [await this.sourceBin(project, sourceBinId)];
    for (let folder = pending.pop(); folder !== undefined && items.size < identifiers.size; folder = pending.pop()) {
      for (const item of await folder.getItems()) {
        const identifier = safeProjectItemId(item);
        if (identifiers.has(identifier)) items.set(identifier, item);
        if (items.size === identifiers.size) break;
        if (item.type === this.app.ProjectItem.TYPE_BIN) pending.push(this.app.FolderItem.cast(item));
      }
    }
    if (items.size !== identifiers.size) {
      throw new Error(`Chỉ tìm thấy ${items.size}/${identifiers.size} Project Item cần thiết. Hãy phân tích lại.`);
    }
    return { project, items };
  }

  private lockedTransaction(
    project: Project,
    undoString: string,
    build: (compound: CompoundAction) => void
  ): boolean {
    let committed = false;
    project.lockedAccess(() => {
      committed = project.executeTransaction(build, undoString);
    });
    return committed;
  }

  private async readSourceEvidence(item: ProjectItem): Promise<SourceEvidence> {
    const clip = this.app.ClipProjectItem.cast(item);
    return {
      parentId: item.getId(),
      name: item.name,
      mediaPath: await clip.getMediaFilePath()
    };
  }
}

function sourceFingerprintRecord(source: SourceClipSnapshot): Record<string, unknown> {
  return {
    parentId: source.parentId,
    name: source.name,
    frameRate: source.frameRate,
    durationFrames: source.durationFrames,
    hasAudio: source.hasAudio,
    mediaPath: source.mediaPath
  };
}

function safeProjectItemId(item: ProjectItem): string {
  try {
    return item.getId();
  } catch {
    return `unreadable:${item.name}`;
  }
}

async function observeTrackItems<T extends ClipTrackItem>(
  items: readonly T[],
  app: premierepro
): Promise<Array<ObservedTrackItem<T>>> {
  return Promise.all(items.map(async (item) => {
    const state = await readTrackItemState(item, app);
    return { item, state, signature: trackItemSignature(state) };
  }));
}

function totalLength(tracks: readonly (readonly unknown[])[]): number {
  return tracks.reduce((total, items) => total + items.length, 0);
}

function groupByStart(states: readonly TrackItemState[]): Map<string, TrackItemState[]> {
  const groups = new Map<string, TrackItemState[]>();
  for (const state of states) {
    const group = groups.get(state.start.ticks);
    if (group === undefined) groups.set(state.start.ticks, [state]);
    else group.push(state);
  }
  return groups;
}

function addedTrackItems<T extends ClipTrackItem>(
  observed: readonly ObservedTrackItem<T>[],
  previousSignatures: readonly string[]
): Array<ObservedTrackItem<T>> {
  const remaining = new Map<string, number>();
  for (const signature of previousSignatures) {
    remaining.set(signature, (remaining.get(signature) ?? 0) + 1);
  }
  const added: Array<ObservedTrackItem<T>> = [];
  for (const candidate of observed) {
    const count = remaining.get(candidate.signature) ?? 0;
    if (count > 0) {
      remaining.set(candidate.signature, count - 1);
    } else {
      added.push(candidate);
    }
  }
  return added;
}

function trackItemSignature(state: TrackItemState): string {
  return [
    trackItemSourceKey(state),
    state.start.ticks,
    state.end.ticks,
    state.inPoint.ticks,
    state.outPoint.ticks
  ].join("|");
}

function trackItemSourceKey(state: TrackItemState): string {
  const path = normalizeMediaPath(state.projectItemMediaPath);
  return path.length > 0 ? `path:${path}|name:${state.projectItemName}` : `id:${state.projectItemId}`;
}

function normalizeMediaPath(path: string | undefined): string {
  return (path ?? "").trim().replace(/\\/g, "/").toLowerCase();
}

function matchesSource(state: TrackItemState, evidence: SourceEvidence): boolean {
  if (state.projectItemId === evidence.parentId) return true;
  const actualPath = normalizeMediaPath(state.projectItemMediaPath);
  const expectedPath = normalizeMediaPath(evidence.mediaPath);
  return actualPath.length > 0 && actualPath === expectedPath && state.projectItemName === evidence.name;
}

function sameTrackItemSource(left: TrackItemState, right: TrackItemState): boolean {
  if (left.projectItemId === right.projectItemId) return true;
  const leftPath = normalizeMediaPath(left.projectItemMediaPath);
  const rightPath = normalizeMediaPath(right.projectItemMediaPath);
  return leftPath.length > 0 && leftPath === rightPath && left.projectItemName === right.projectItemName;
}

function trackItemDiagnostic(state: TrackItemState): Readonly<Record<string, unknown>> {
  return {
    projectItemId: state.projectItemId,
    projectItemName: state.projectItemName,
    hasMediaPath: normalizeMediaPath(state.projectItemMediaPath).length > 0,
    startTicks: state.start.ticks,
    endTicks: state.end.ticks,
    inTicks: state.inPoint.ticks,
    outTicks: state.outPoint.ticks
  };
}

async function readTrackItemState(item: ClipTrackItem, app: premierepro): Promise<TrackItemState> {
  const [projectItem, start, end, duration, inPoint, outPoint] = await Promise.all([
    item.getProjectItem(),
    item.getStartTime(),
    item.getEndTime(),
    item.getDuration(),
    item.getInPoint(),
    item.getOutPoint()
  ]);
  let projectItemMediaPath: string | undefined;
  try {
    projectItemMediaPath = await app.ClipProjectItem.cast(projectItem).getMediaFilePath();
  } catch {
    projectItemMediaPath = undefined;
  }
  return {
    projectItemId: projectItem.getId(),
    projectItemName: projectItem.name,
    ...(projectItemMediaPath === undefined ? {} : { projectItemMediaPath }),
    start,
    end,
    duration,
    inPoint,
    outPoint
  };
}

function validateTrackItemState(
  state: TrackItemState,
  chunk: ClipChunk,
  sourceEvidence: SourceEvidence,
  outputIndex: number,
  expectedStart: TickTime,
  expectedEnd: TickTime,
  expectedIn: TickTime,
  expectedOut: TickTime,
  sourceTolerance: TickTime
): void {
  if (!matchesSource(state, sourceEvidence)) {
    throw new Error(
      `Sai clip gốc tại output ${outputIndex + 1}: expected ${chunk.parentId}, actual ${state.projectItemId}.`
    );
  }
  if (state.start.ticks !== expectedStart.ticks) {
    throw new Error(
      `Phát hiện gap/overlap tại output ${outputIndex + 1}: expected start ${expectedStart.ticks}, actual ${state.start.ticks}.`
    );
  }
  if (state.end.ticks !== expectedEnd.ticks) {
    throw new Error(
      `Sai timeline end tại output ${outputIndex + 1}: expected ${expectedEnd.ticks}, actual ${state.end.ticks}.`
    );
  }
  assertIntervalConsistency(state, outputIndex);
  assertSourceBoundary(state, expectedIn, expectedOut, sourceTolerance, outputIndex);
}

function assertIntervalConsistency(state: TrackItemState, outputIndex: number): void {
  const interval = BigInt(state.end.ticks) - BigInt(state.start.ticks);
  if (interval <= 0n) throw new Error(`Duration timeline không hợp lệ tại output ${outputIndex + 1}.`);
  if (interval !== BigInt(state.duration.ticks)) {
    throw new Error(
      `Timeline duration không khớp end-start tại output ${outputIndex + 1}: ` +
      `interval=${interval.toString()}, duration=${state.duration.ticks}.`
    );
  }
}

function assertSourceBoundary(
  state: TrackItemState,
  expectedIn: TickTime,
  expectedOut: TickTime,
  sourceTolerance: TickTime,
  outputIndex: number
): void {
  const tolerance = BigInt(sourceTolerance.ticks);
  if (tickDistance(state.inPoint.ticks, expectedIn.ticks) > tolerance) {
    throw new Error(
      `Sai source in tại output ${outputIndex + 1}: expected ${expectedIn.ticks}, actual ${state.inPoint.ticks}.`
    );
  }
  if (tickDistance(state.outPoint.ticks, expectedOut.ticks) > tolerance) {
    throw new Error(
      `Sai source out tại output ${outputIndex + 1}: expected ${expectedOut.ticks}, actual ${state.outPoint.ticks}.`
    );
  }
}

function assertDurationConform(
  state: TrackItemState,
  expectedIn: TickTime,
  expectedOut: TickTime,
  sequenceFrame: TickTime,
  outputIndex: number
): void {
  const sourceSpan = BigInt(expectedOut.ticks) - BigInt(expectedIn.ticks);
  if (tickDistance(state.duration.ticks, sourceSpan.toString()) > BigInt(sequenceFrame.ticks)) {
    throw new Error(
      `Sai duration sau conform tại output ${outputIndex + 1}: source=${sourceSpan.toString()}, timeline=${state.duration.ticks}.`
    );
  }
}

function tickDistance(left: string, right: string): bigint {
  const difference = BigInt(left) - BigInt(right);
  return difference < 0n ? -difference : difference;
}

async function sortVideoItemsByStart(items: readonly VideoClipTrackItem[]): Promise<VideoClipTrackItem[]> {
  const withStart = await Promise.all(items.map(async (item) => ({ item, start: BigInt((await item.getStartTime()).ticks) })));
  return withStart.sort((left, right) => left.start < right.start ? -1 : left.start > right.start ? 1 : 0).map(({ item }) => item);
}

function rejectionReasonCounts(rejected: readonly RejectedSource[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const item of rejected) counts[item.reason] = (counts[item.reason] ?? 0) + 1;
  return counts;
}

function isStillImagePath(mediaPath: string): boolean {
  const normalized = mediaPath.split(/[?#]/, 1)[0]?.replaceAll("\\", "/").toLowerCase() ?? "";
  const fileName = normalized.slice(normalized.lastIndexOf("/") + 1);
  const extensionIndex = fileName.lastIndexOf(".");
  return extensionIndex >= 0 && STILL_IMAGE_EXTENSIONS.has(fileName.slice(extensionIndex));
}

async function wait(milliseconds: number): Promise<void> {
  await new Promise<void>((resolve) => globalThis.setTimeout(resolve, milliseconds));
}
