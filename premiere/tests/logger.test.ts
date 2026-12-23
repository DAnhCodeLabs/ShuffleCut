import { describe, expect, it } from "vitest";
import { SavedLogFile } from "../src/infrastructure/log-file";
import { SessionLogger } from "../src/infrastructure/logger";

describe("session logger", () => {
  it("keeps bounded diagnostics in memory with the running version and error detail", () => {
    const logger = new SessionLogger("9.9.9");
    logger.error("Expected failure", new Error("boom"));
    expect(logger.getSessionText()).toContain('"version":"9.9.9"');
    expect(logger.getSessionText()).toContain("boom");
    for (let index = 0; index < 10_000; index += 1) logger.info(`entry ${index}`);
    expect(logger.getSessionText().split("\n")).toHaveLength(10_000);
    expect(logger.getSessionText()).not.toContain("boom");
  });

  it("writes the log only to the file picked by the operator", async () => {
    const logger = new SessionLogger("9.9.9");
    const written: string[] = [];
    const picked = new SavedLogFile({
      getFileForSaving: async (name) => {
        expect(name).toMatch(/^shufflecut-\d{8}-\d{6}\.log$/);
        return { name, write: async (data) => written.push(data) };
      }
    }, logger);
    expect(await picked.save()).toMatch(/\.log$/);
    expect(written).toEqual([logger.getSessionText()]);

    const cancelled = new SavedLogFile({ getFileForSaving: async () => null }, logger);
    expect(await cancelled.save()).toBeUndefined();
  });
});
