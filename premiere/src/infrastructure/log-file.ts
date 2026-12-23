import type { LogFileWriter, LogSink } from "../application/contracts";

export interface UxpFileSystem {
  getFileForSaving(
    suggestedName: string,
    options: { readonly types: readonly string[] }
  ): Promise<{ readonly name: string; write(data: string): Promise<number> } | null>;
}

/** Writes the session log only to a file the operator picks in the system Save dialog. */
export class SavedLogFile implements LogFileWriter {
  public constructor(
    private readonly fileSystem: UxpFileSystem,
    private readonly logger: LogSink
  ) {}

  public async save(): Promise<string | undefined> {
    const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
    const file = await this.fileSystem.getFileForSaving(`shufflecut-${stamp}.log`, { types: ["log", "txt"] });
    if (file === null) return undefined;
    await file.write(this.logger.getSessionText());
    return file.name;
  }
}
