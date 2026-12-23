import type { LogSink } from "../application/contracts";

// One applied output writes roughly ten entries; this keeps complete diagnostics for ~1,000 outputs.
const MAX_SESSION_ENTRIES = 10_000;

interface LogEntry {
  readonly timestamp: string;
  readonly level: "INFO" | "ERROR";
  readonly message: string;
  readonly data: Readonly<Record<string, unknown>>;
}

function serializeError(error: unknown): unknown {
  if (error instanceof Error) return { name: error.name, message: error.message, stack: error.stack };
  return error;
}

/** Bounded in-memory session log. It reaches disk only when the operator saves it. */
export class SessionLogger implements LogSink {
  private readonly entries: LogEntry[] = [];

  public constructor(version: string) {
    this.info("Panel session started", { version });
  }

  public info(message: string, data: Readonly<Record<string, unknown>> = {}): void {
    this.append("INFO", message, data);
  }

  public error(
    message: string,
    error?: unknown,
    data: Readonly<Record<string, unknown>> = {}
  ): void {
    this.append("ERROR", message, { ...data, error: serializeError(error) });
  }

  public getSessionText(): string {
    return this.entries
      .map((entry) => `${entry.timestamp} ${entry.level} ${entry.message} ${JSON.stringify(entry.data)}`)
      .join("\n");
  }

  private append(level: LogEntry["level"], message: string, data: LogEntry["data"]): void {
    const entry: LogEntry = { timestamp: new Date().toISOString(), level, message, data };
    this.entries.push(entry);
    if (this.entries.length > MAX_SESSION_ENTRIES) this.entries.shift();
    console.log(`${entry.timestamp} ${level} ${message}`, data);
  }
}
