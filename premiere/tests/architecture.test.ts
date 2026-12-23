import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

describe("architecture boundaries", () => {
  it("keeps the domain independent from presentation and Premiere UXP", () => {
    for (const file of ["models.ts", "frame-math.ts", "hash.ts", "chunking.ts", "scheduling.ts", "planning.ts"]) {
      const content = readFileSync(resolve(import.meta.dirname, "..", "src", "domain", file), "utf8");
      expect(content).not.toMatch(/premierepro|presentation|integration|document\./);
    }
  });

  it("does not expose sequence creation in the Premiere backend", () => {
    const content = readFileSync(
      resolve(import.meta.dirname, "..", "src", "integration", "premiere-backend.ts"),
      "utf8"
    );
    expect(content).not.toMatch(/\.createSequence(?:FromMedia|WithPresetPath)?\s*\(/);
    expect(content).not.toMatch(/\.deleteSequence\s*\(/);
    expect(content).not.toMatch(/\.save\s*\(/);
  });

  it("keeps Premiere mutation actions inside locked access and avoids native source caching", () => {
    const content = readFileSync(
      resolve(import.meta.dirname, "..", "src", "integration", "premiere-backend.ts"),
      "utf8"
    );
    expect(content).toContain("project.lockedAccess");
    expect(content).toContain("lockedTransaction(project");
    expect(content).not.toContain("nativeSources");
  });

  it("inserts original Project Items and trims TrackItems without generated subclips", () => {
    const content = readFileSync(
      resolve(import.meta.dirname, "..", "src", "integration", "premiere-backend.ts"),
      "utf8"
    );
    expect(content).toContain("createInsertProjectItemAction(source");
    expect(content).toContain("createSetInPointAction(inPoint)");
    expect(content).toContain("createSetOutPointAction(effectiveOutPoint)");
    expect(content).toContain("createMoveAction(delta)");
    expect(content).not.toContain("item.createSetStartAction");
    expect(content).not.toContain("item.createSetEndAction");
    expect(content).not.toContain("createSubClipAction");
    expect(content).not.toContain("Bounded subclips created");
  });

  it("runs entirely inside Premiere with only the features UXP supports", () => {
    const read = (...path: string[]): string => readFileSync(resolve(import.meta.dirname, "..", ...path), "utf8");
    const html = read("public", "index.html");
    const css = read("public", "styles.css");
    const manifest = JSON.parse(read("public", "manifest.json")) as Record<string, unknown>;
    expect(html).not.toMatch(/<sp-|<(?:table|ul|li)\b|\shidden[\s>]/);
    expect(css).not.toMatch(/display:\s*grid|grid-template|--uxp-host-|\bgap:|transition:|animation:/);
    expect(css).not.toMatch(/overflow(?:-[xy])?:\s*(?:auto|scroll)/);
    expect(manifest.requiredPermissions).toEqual({ localFileSystem: "request" });
    expect(manifest.version).toBe((JSON.parse(read("package.json")) as { version: string }).version);
    const sources = readdirSync(resolve(import.meta.dirname, "..", "src"), { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".ts"))
      .map((file) => read("src", file))
      .join("\n");
    expect(sources).not.toMatch(/WebSocket|ws:\/\/|fetch\(|(?:\.\.\/){3}/);
  });

  it("provides every element id the panel view looks up", () => {
    const html = readFileSync(resolve(import.meta.dirname, "..", "public", "index.html"), "utf8");
    const view = readFileSync(resolve(import.meta.dirname, "..", "src", "presentation", "auto-sequence-panel.ts"), "utf8");
    const ids = [...view.matchAll(/(?:byId(?:<\w+>)?|onClick|setText|setButton|setClass)\("([^"]+)"/g)].map((match) => match[1]);
    expect(ids.length).toBeGreaterThan(20);
    for (const id of ids) expect(html).toContain(`id="${id ?? ""}"`);
  });

  it("keeps the panel controller free of DOM and Premiere access", () => {
    const controller = readFileSync(resolve(import.meta.dirname, "..", "src", "presentation", "panel-controller.ts"), "utf8");
    expect(controller).not.toMatch(/document\.|premierepro|integration|infrastructure/);
  });
});
