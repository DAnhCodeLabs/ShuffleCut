import type { premierepro } from "@adobe/premierepro";
import { describe, expect, it, vi } from "vitest";
import { ApplyCancelledError, type LogSink } from "../src/application/contracts";
import { createEditPlan } from "../src/domain/planning";
import { PremiereBackend } from "../src/integration/premiere-backend";

interface FakeAction {
  readonly kind?: "source-in" | "source-out" | "timeline-move";
  run(): void;
}
interface FakeHostLock { depth: number }
const FAKE_TICKS_PER_SECOND = 24_000_000;

class FakeTime {
  public readonly ticks: string;
  public readonly ticksNumber: number;

  public constructor(public readonly seconds: number) {
    this.ticksNumber = Math.round(seconds * FAKE_TICKS_PER_SECOND);
    this.ticks = String(this.ticksNumber);
  }

  public add(other: FakeTime): FakeTime { return new FakeTime(this.seconds + other.seconds); }
  public subtract(other: FakeTime): FakeTime { return new FakeTime(this.seconds - other.seconds); }
  public alignToNearestFrame(rate: { value: number }): FakeTime {
    return new FakeTime(Math.round(this.seconds * rate.value) / rate.value);
  }
}

interface FakeProjectItem {
  readonly name: string;
  readonly type: number;
  readonly durationSeconds?: number;
  readonly hasAudio?: boolean;
  getId(): string;
  getParentBin(): FakeFolder;
  getMediaFilePath?(): Promise<string>;
}

class FakeFolder implements FakeProjectItem {
  public readonly type = 2;
  public readonly items: FakeProjectItem[] = [];
  public getItemsCalls = 0;
  public constructor(public readonly name: string, private readonly id: string) {}
  public getId(): string { return this.id; }
  public getParentBin(): this { return this; }
  public async getItems(): Promise<FakeProjectItem[]> {
    this.getItemsCalls += 1;
    return [...this.items];
  }
  public createRemoveItemAction(item: FakeProjectItem): FakeAction {
    return { run: () => { const index = this.items.indexOf(item); if (index >= 0) this.items.splice(index, 1); } };
  }
}

class FakeClip implements FakeProjectItem {
  public readonly type = 1;
  public constructor(
    public readonly name: string,
    private readonly id: string,
    private readonly folder: FakeFolder,
    public readonly durationSeconds = 32,
    public readonly hasAudio = true,
    _hostLock?: FakeHostLock,
    private offlineChecksRemaining = 0,
    private readonly mediaPath = `C:/media/${id}.mp4`,
    private readonly frameRate = 30
  ) {}
  public getId(): string { return this.id; }
  public getParentBin(): FakeFolder { return this.folder; }
  public async isSequence(): Promise<boolean> { return false; }
  public async isOffline(): Promise<boolean> {
    if (this.offlineChecksRemaining <= 0) return false;
    this.offlineChecksRemaining -= 1;
    return true;
  }
  public async isMergedClip(): Promise<boolean> { return false; }
  public async isMulticamClip(): Promise<boolean> { return false; }
  public async getComponentChain(mediaType: number): Promise<object | null> {
    return mediaType === 2 || (mediaType === 3 && this.hasAudio) ? {} : null;
  }
  public async getFootageInterpretation(): Promise<{ getFrameRate(): number }> {
    return { getFrameRate: () => this.frameRate };
  }
  public async getMedia(): Promise<{ getDuration(): FakeTime; getStart(): FakeTime }> {
    return { getDuration: () => new FakeTime(this.durationSeconds), getStart: () => new FakeTime(0) };
  }
  public async getMediaFilePath(): Promise<string> { return this.mediaPath; }
}

class FakeTrackProjectItem implements FakeProjectItem {
  public readonly name: string;
  public readonly type: number;
  public readonly durationSeconds: number;
  public readonly hasAudio: boolean;

  public constructor(private readonly source: FakeProjectItem) {
    this.name = source.name;
    this.type = source.type;
    this.durationSeconds = source.durationSeconds ?? 0;
    this.hasAudio = source.hasAudio ?? false;
  }
  public getId(): string { return `${this.source.getId()}-track-wrapper`; }
  public getParentBin(): FakeFolder { return this.source.getParentBin(); }
  public async getMediaFilePath(): Promise<string> {
    return this.source.getMediaFilePath?.() ?? "";
  }
}

class FakeTrackItem {
  private inPoint = 0;
  private outPoint: number;

  public constructor(
    private readonly projectItem: FakeProjectItem,
    private start: number,
    private readonly hostLock: FakeHostLock,
    private readonly moveWriteOffset = 0
  ) {
    this.outPoint = projectItem.durationSeconds ?? 0;
  }
  public async getProjectItem(): Promise<FakeProjectItem> { return this.projectItem; }
  public async getStartTime(): Promise<FakeTime> { return new FakeTime(this.start); }
  public async getEndTime(): Promise<FakeTime> { return new FakeTime(this.start + this.outPoint - this.inPoint); }
  public async getDuration(): Promise<FakeTime> { return new FakeTime(this.outPoint - this.inPoint); }
  public async getInPoint(): Promise<FakeTime> { return new FakeTime(this.inPoint); }
  public async getOutPoint(): Promise<FakeTime> { return new FakeTime(this.outPoint); }
  public createSetInPointAction(time: FakeTime): FakeAction {
    this.assertLocked();
    return {
      kind: "source-in",
      run: () => {
        this.start += time.seconds - this.inPoint;
        this.inPoint = time.seconds;
      }
    };
  }
  public createSetOutPointAction(time: FakeTime): FakeAction {
    this.assertLocked();
    return { kind: "source-out", run: () => { this.outPoint = time.seconds; } };
  }
  public createMoveAction(time: FakeTime): FakeAction {
    this.assertLocked();
    return { kind: "timeline-move", run: () => { this.start += time.seconds + this.moveWriteOffset; } };
  }
  private assertLocked(): void {
    if (this.hostLock.depth === 0) throw new Error("TrackItem mutation must run inside Project.lockedAccess");
  }
}

interface FakeSelection {
  readonly items: Set<FakeTrackItem>;
  addItem(item: FakeTrackItem): boolean;
}

class FakeTrack {
  public readonly clips: FakeTrackItem[] = [];
  private hiddenReadsRemaining = 0;
  public hideNewestForReads(count: number): void { this.hiddenReadsRemaining = count; }
  public getTrackItems(type: number): FakeTrackItem[] {
    if (type !== 1) return [];
    if (this.hiddenReadsRemaining > 0) {
      this.hiddenReadsRemaining -= 1;
      return this.clips.slice(0, -1);
    }
    return [...this.clips];
  }
}

class FakeSequence {
  public readonly guid = { toString: () => "sequence-1" };
  public readonly name = "Selected Empty Sequence";
  public readonly video = new FakeTrack();
  public readonly audio = new FakeTrack();
  public constructor(private readonly frameRate = 30) {}
  public async getSettings(): Promise<{ getVideoFrameRate(): { value: number; ticksPerFrame: number } }> {
    return {
      getVideoFrameRate: () => ({
        value: this.frameRate,
        ticksPerFrame: Math.round(FAKE_TICKS_PER_SECOND / this.frameRate)
      })
    };
  }
  public async getVideoTrackCount(): Promise<number> { return 1; }
  public async getVideoTrack(): Promise<FakeTrack> { return this.video; }
  public async getAudioTrackCount(): Promise<number> { return 1; }
  public async getAudioTrack(): Promise<FakeTrack> { return this.audio; }
  public async getCaptionTrackCount(): Promise<number> { return 0; }
}

class FakeProject {
  public readonly guid = { toString: () => "project-1" };
  public readonly name = "Premiere Test Project";
  public readonly path = "C:/project/test.prproj";
  public lockedAccessCalls = 0;
  public insertionBin: FakeFolder | undefined;
  public root: FakeFolder | undefined;
  public constructor(
    private readonly folder: FakeFolder,
    private readonly sequence: FakeSequence,
    private readonly hostLock: FakeHostLock
  ) {}
  public async getInsertionBin(): Promise<FakeFolder> { return this.insertionBin ?? this.folder; }
  public async getRootItem(): Promise<FakeFolder> { return this.root ?? this.folder; }
  public async getSequences(): Promise<FakeSequence[]> { return [this.sequence]; }
  public executeTransaction(
    callback: (compound: { addAction(action: FakeAction): boolean }) => void
  ): boolean {
    if (this.hostLock.depth === 0) throw new Error("executeTransaction must run inside Project.lockedAccess");
    const actions: FakeAction[] = [];
    callback({ addAction: (action) => { actions.push(action); return true; } });
    const combinesSourceAndTimeline = actions.some((action) => action.kind?.startsWith("source-")) &&
      actions.some((action) => action.kind?.startsWith("timeline-"));
    actions.forEach((action) => {
      // Premiere may recalculate/invalidate the TrackItem wrapper after source In/Out changes.
      // Model the observed host behavior so a single mixed transaction cannot regress silently.
      if (combinesSourceAndTimeline && action.kind?.startsWith("timeline-")) return;
      action.run();
    });
    return true;
  }
  public lockedAccess(callback: () => void): void {
    this.lockedAccessCalls += 1;
    this.hostLock.depth += 1;
    try {
      callback();
    } finally {
      this.hostLock.depth -= 1;
    }
  }
}

class QuietLogger implements LogSink {
  public info(): void {}
  public error(): void {}
  public getSessionText(): string { return ""; }
}

function createFakeApp(
  sequence: FakeSequence,
  project: FakeProject,
  hostLock: FakeHostLock,
  options: {
    readonly gapAtInsert?: number;
    readonly persistentGapAtInsert?: number;
    readonly alternateTrackItemId?: boolean;
    readonly visibilityDelayReads?: number;
    readonly failRollback?: boolean;
  } = {}
): premierepro {
  let insertIndex = 0;
  const app = {
    Project: { getActiveProject: async () => project },
    ProjectItem: {
      TYPE_CLIP: 1, TYPE_BIN: 2, TYPE_COMPOUND: 3, TYPE_FILE: 4, TYPE_ROOT: 5,
      cast: (item: FakeProjectItem) => item
    },
    FolderItem: { cast: (item: FakeFolder) => item },
    ClipProjectItem: { cast: (item: FakeClip) => item },
    Constants: {
      MediaType: { ANY: 0, DATA: 1, VIDEO: 2, AUDIO: 3 },
      TrackItemType: { EMPTY: 0, CLIP: 1, TRANSITION: 2, PREVIEW: 3, FEEDBACK: 4 }
    },
    FrameRate: {
      createWithValue: (value: number) => ({
        value,
        ticksPerFrame: Math.round(FAKE_TICKS_PER_SECOND / value)
      })
    },
    TickTime: {
      TIME_ZERO: new FakeTime(0),
      createWithTicks: (ticks: string) => new FakeTime(Number(ticks) / FAKE_TICKS_PER_SECOND),
      createWithFrameAndFrameRate: (frames: number, rate: { value: number }) => new FakeTime(frames / rate.value)
    },
    SequenceEditor: {
      getEditor: () => ({
        createInsertProjectItemAction: (
          item: FakeProjectItem,
          time: FakeTime
        ): FakeAction => {
          if (hostLock.depth === 0) throw new Error("createInsertProjectItemAction must run inside Project.lockedAccess");
          const currentIndex = insertIndex;
          insertIndex += 1;
          return {
            run: () => {
              const injectedGap = options.gapAtInsert === currentIndex ? 1 / 30 : 0;
              const start = time.seconds + injectedGap;
              const persistentGap = options.persistentGapAtInsert === currentIndex ? 1 / 30 : 0;
              const timelineItem = options.alternateTrackItemId ? new FakeTrackProjectItem(item) : item;
              sequence.video.clips.push(new FakeTrackItem(timelineItem, start, hostLock, persistentGap));
              if (item.hasAudio) sequence.audio.clips.push(new FakeTrackItem(timelineItem, start, hostLock, persistentGap));
              const hiddenReads = options.visibilityDelayReads ?? 0;
              sequence.video.hideNewestForReads(hiddenReads);
              if (item.hasAudio) sequence.audio.hideNewestForReads(hiddenReads);
            }
          };
        },
        createRemoveItemsAction: (selection: FakeSelection): FakeAction => {
          if (options.failRollback) throw new Error("host refused removal");
          return {
            run: () => {
              for (const track of [sequence.video, sequence.audio]) {
                const kept = track.clips.filter((clip) => !selection.items.has(clip));
                track.clips.splice(0, track.clips.length, ...kept);
              }
            }
          };
        }
      })
    },
    TrackItemSelection: {
      createEmptySelection: (callback: (selection: FakeSelection) => void) => {
        const items = new Set<FakeTrackItem>();
        callback({ items, addItem: (item) => { items.add(item); return true; } });
        return true;
      }
    }
  };
  return app as unknown as premierepro;
}

describe("Premiere UXP backend contract", () => {
  it("fails a stalled context read with an actionable timeout", async () => {
    vi.useFakeTimers();
    try {
      const stalledApp = {
        Project: { getActiveProject: () => new Promise(() => undefined) }
      } as unknown as premierepro;
      const backend = new PremiereBackend(stalledApp, new QuietLogger());
      const pending = expect(backend.getContext()).rejects.toThrow(
        "Project.getActiveProject không phản hồi sau 10 giây"
      );
      await vi.advanceTimersByTimeAsync(10_000);
      await pending;
    } finally {
      vi.useRealTimers();
    }
  });

  it("collects the insertion bin and writes the selected existing empty sequence", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-b.mp4", "clip-b", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-c.mp4", "clip-c", folder, 12, true, hostLock));
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock),
      new QuietLogger(),
      async () => undefined
    );

    const context = await backend.getContext();
    expect(context.projectPath).toBe("C:/project/test.prproj");
    expect(context.sequences).toEqual([{ guid: "sequence-1", name: "Selected Empty Sequence" }]);
    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 314159);
    const progress: string[] = [];
    folder.getItemsCalls = 0;
    const result = await backend.applyPlan(plan, {
      onProgress: (completed, total) => { progress.push(`${completed}/${total}`); }
    });

    expect(result.insertedVideoItems).toBe(plan.chunks.length);
    expect(progress).toEqual(plan.chunks.map((_, index) => `${index + 1}/${plan.chunks.length}`));
    expect(sequence.video.clips).toHaveLength(plan.chunks.length);
    expect(sequence.audio.clips).toHaveLength(plan.chunks.length);
    expect(folder.items.filter((item) => item.name.startsWith("__TP_"))).toHaveLength(0);
    const withStarts = await Promise.all(
      sequence.video.clips.map(async (item) => ({ item, start: (await item.getStartTime()).seconds }))
    );
    const sortedVideo = withStarts.sort((left, right) => left.start - right.start).map(({ item }) => item);
    expect(sortedVideo).toHaveLength(plan.chunks.length);
    for (let index = 0; index < sortedVideo.length; index += 1) {
      const item = sortedVideo[index];
      const chunk = plan.chunks[index];
      expect(item).toBeDefined();
      expect(chunk).toBeDefined();
      if (item === undefined || chunk === undefined) continue;
      expect((await item.getProjectItem()).getId()).toBe(chunk.parentId);
      if (index > 0) {
        const previous = sortedVideo[index - 1];
        expect(previous).toBeDefined();
        if (previous !== undefined) {
          expect((await item.getStartTime()).ticks).toBe((await previous.getEndTime()).ticks);
        }
      }
    }
    expect(project.lockedAccessCalls).toBeGreaterThanOrEqual(2);
    expect(folder.getItemsCalls).toBeGreaterThanOrEqual(plan.chunks.length);
    const collectedAgain = await backend.collectSources();
    expect(collectedAgain.sources).toHaveLength(3);
  });

  it("writes mixed-FPS chunks from original Project Items with exact timeline continuity", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-23976.mp4", "clip-23976", folder, 41, true, hostLock, 0, "C:/media/23976.mp4", 23.976));
    folder.items.push(new FakeClip("clip-25.mp4", "clip-25", folder, 31, true, hostLock, 0, "C:/media/25.mp4", 25));
    folder.items.push(new FakeClip("clip-2997.mp4", "clip-2997", folder, 14, false, hostLock, 0, "C:/media/2997.mp4", 29.97));
    folder.items.push(new FakeClip("clip-5994.mp4", "clip-5994", folder, 16, true, hostLock, 0, "C:/media/5994.mp4", 59.94));
    const sequence = new FakeSequence(29.97);
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 271828);
    await backend.applyPlan(plan);

    const states = await Promise.all(sequence.video.clips.map(async (item) => ({
      item,
      start: await item.getStartTime()
    })));
    states.sort((left, right) => left.start.seconds - right.start.seconds);
    expect(states).toHaveLength(plan.chunks.length);
    for (let index = 0; index < states.length; index += 1) {
      const current = states[index];
      const chunk = plan.chunks[index];
      expect(current).toBeDefined();
      expect(chunk).toBeDefined();
      if (current === undefined || chunk === undefined) continue;
      expect((await current.item.getProjectItem()).getId()).toBe(chunk.parentId);
      if (index > 0) {
        const previous = states[index - 1];
        expect(previous).toBeDefined();
        if (previous !== undefined) {
          expect(current.start.ticks).toBe((await previous.item.getEndTime()).ticks);
        }
      }
    }
    expect(folder.items).toHaveLength(4);
  });

  it("normalizes an insert-time position offset before trimming output 1", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-b.mp4", "clip-b", folder, 12, true, hostLock));
    const sequence = new FakeSequence(29.97);
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock, { gapAtInsert: 0 }),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 1234);

    await expect(backend.applyPlan(plan)).resolves.toEqual({
      sequenceName: "Selected Empty Sequence",
      insertedVideoItems: plan.chunks.length
    });
    const first = sequence.video.clips[0];
    expect(first).toBeDefined();
    if (first !== undefined) expect((await first.getStartTime()).ticks).toBe("0");
  });

  it("verifies a host TrackItem wrapper by original media evidence", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-b.mp4", "clip-b", folder, 12, true, hostLock));
    const sequence = new FakeSequence(29.97);
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock, { alternateTrackItemId: true }),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 4321);

    await expect(backend.applyPlan(plan)).resolves.toEqual({
      sequenceName: "Selected Empty Sequence",
      insertedVideoItems: plan.chunks.length
    });
    expect((await sequence.video.clips[0]?.getProjectItem())?.getId()).toContain("-track-wrapper");
  });

  it("waits for TrackItems that become visible after the insert transaction", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-b.mp4", "clip-b", folder, 12, true, hostLock));
    const sequence = new FakeSequence(29.97);
    const project = new FakeProject(folder, sequence, hostLock);
    const pause = vi.fn(async () => undefined);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock, { visibilityDelayReads: 1 }),
      new QuietLogger(),
      pause
    );

    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 9876);

    await expect(backend.applyPlan(plan)).resolves.toEqual({
      sequenceName: "Selected Empty Sequence",
      insertedVideoItems: plan.chunks.length
    });
    expect(pause).toHaveBeenCalled();
  });

  it("rolls back when Premiere preserves a one-frame gap after Move", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    folder.items.push(new FakeClip("clip-b.mp4", "clip-b", folder, 32, true, hostLock));
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock, { persistentGapAtInsert: 1 }),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();
    const target = await backend.inspectSequence("sequence-1");
    const plan = createEditPlan(collected, target, 1234);

    await expect(backend.applyPlan(plan)).rejects.toThrow("Sequence đã được hoàn tác về trạng thái trống");
    expect(sequence.video.clips).toHaveLength(0);
    expect(sequence.audio.clips).toHaveLength(0);
    expect(folder.items.filter((item) => item.name.startsWith("__TP_"))).toHaveLength(0);
  });

  async function prepare(clipCount: number, options: Parameters<typeof createFakeApp>[3] = {}): Promise<{
    backend: PremiereBackend; sequence: FakeSequence; project: FakeProject; folder: FakeFolder;
    hostLock: FakeHostLock; plan: ReturnType<typeof createEditPlan>;
  }> {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    for (let index = 0; index < clipCount; index += 1) {
      folder.items.push(new FakeClip(`clip-${index}.mp4`, `clip-${index}`, folder, 12, true, hostLock));
    }
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock, options), new QuietLogger(), async () => undefined
    );
    const plan = createEditPlan(await backend.collectSources(), await backend.inspectSequence("sequence-1"), 7);
    return { backend, sequence, project, folder, hostLock, plan };
  }

  it("keeps writing from the analyzed bin when the operator selects another bin", async () => {
    const { backend, sequence, project, folder, plan } = await prepare(6);
    const other = new FakeFolder("OTHER", "bin-2");
    project.root = new FakeFolder("ROOT", "root");
    project.root.items.push(other, folder);
    await backend.applyPlan(plan, { onProgress: () => { project.insertionBin = other; } });
    expect(sequence.video.clips).toHaveLength(6);
  });

  it("stops on request and removes everything written so far", async () => {
    const { backend, sequence, plan } = await prepare(6);
    let written = 0;
    await expect(backend.applyPlan(plan, {
      onProgress: (completed) => { written = completed; },
      isCancelled: () => written === 3
    })).rejects.toBeInstanceOf(ApplyCancelledError);
    expect(written).toBe(3);
    expect(sequence.video.clips).toHaveLength(0);
    expect(sequence.audio.clips).toHaveLength(0);
  });

  it("never removes a clip the operator added while the tool was writing", async () => {
    const { backend, sequence, folder, hostLock, plan } = await prepare(6);
    const foreign = new FakeTrackItem(new FakeClip("mine.mp4", "mine", folder), 9_000, hostLock);
    await expect(backend.applyPlan(plan, {
      onProgress: (completed) => { if (completed === 3) sequence.video.clips.push(foreign); }
    })).rejects.toThrow("đã được hoàn tác; giữ nguyên 1 clip khác");
    expect(sequence.video.clips).toEqual([foreign]);
    expect(sequence.audio.clips).toHaveLength(0);
  });

  it("reports the original error when the rollback itself fails", async () => {
    const { backend, plan } = await prepare(4, { persistentGapAtInsert: 1, failRollback: true });
    await expect(backend.applyPlan(plan)).rejects.toThrow(/gap\/overlap tại output 2.*Không thể tự hoàn tác/);
  });

  it("reads track items linearly in the number of outputs", async () => {
    const reads = async (clipCount: number): Promise<number> => {
      const { backend, plan } = await prepare(clipCount);
      const spy = vi.spyOn(FakeTrackItem.prototype, "getStartTime");
      await backend.applyPlan(plan);
      const calls = spy.mock.calls.length;
      spy.mockRestore();
      return calls;
    };
    expect(await reads(80)).toBeLessThanOrEqual(2 * (await reads(40)) + 10);
  });

  it("waits for transient offline media before accepting a source snapshot", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("warming-up.mp4", "clip-a", folder, 32, true, hostLock, 2));
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();

    expect(collected.sources.map((source) => source.name)).toEqual(["warming-up.mp4"]);
    expect(collected.rejected).toEqual([]);
  });

  it("fails instead of producing a partial plan while media remains offline", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip("offline.mp4", "clip-a", folder, 32, true, hostLock, 100));
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock),
      new QuietLogger(),
      async () => undefined
    );

    await expect(backend.collectSources()).rejects.toThrow("Premiere chưa nạp xong media");
  });

  it("rejects a still image before its sentinel duration can create thousands of chunks", async () => {
    const hostLock: FakeHostLock = { depth: 0 };
    const folder = new FakeFolder("VIDEO", "bin-1");
    folder.items.push(new FakeClip(
      "poster.jpg", "still-a", folder, 43_200, false, hostLock, 0, "C:/media/poster.JPG"
    ));
    folder.items.push(new FakeClip("clip-a.mp4", "clip-a", folder, 32, true, hostLock));
    const sequence = new FakeSequence();
    const project = new FakeProject(folder, sequence, hostLock);
    const backend = new PremiereBackend(
      createFakeApp(sequence, project, hostLock),
      new QuietLogger(),
      async () => undefined
    );

    const collected = await backend.collectSources();

    expect(collected.sources.map((source) => source.name)).toEqual(["clip-a.mp4"]);
    expect(collected.rejected).toEqual([expect.objectContaining({
      name: "poster.jpg",
      reason: "UNSUPPORTED_MEDIA"
    })]);
  });
});
