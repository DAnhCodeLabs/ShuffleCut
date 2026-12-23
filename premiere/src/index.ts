import type { premierepro } from "@adobe/premierepro";
import { version } from "../public/manifest.json";
import { AutomationService } from "./application/service";
import { SavedLogFile, type UxpFileSystem } from "./infrastructure/log-file";
import { SessionLogger } from "./infrastructure/logger";
import { PremiereBackend } from "./integration/premiere-backend";
import { AutoSequencePanel } from "./presentation/auto-sequence-panel";
import { PanelController } from "./presentation/panel-controller";

interface UxpRuntime {
  readonly storage: { readonly localFileSystem: UxpFileSystem };
  readonly entrypoints: {
    setup(definition: {
      panels: { autoSequencePanel: { create(): void; show(): void } };
    }): void;
  };
}

const app = require("premierepro") as premierepro;
const uxp = require("uxp") as UxpRuntime;
const logger = new SessionLogger(version);
const service = new AutomationService(new PremiereBackend(app, logger), logger);
const controller = new PanelController(service, new SavedLogFile(uxp.storage.localFileSystem, logger));
const panel = new AutoSequencePanel(controller);

// Premiere fires `show` once and never fires `hide`; `mount` is idempotent, so either hook may win.
uxp.entrypoints.setup({
  panels: {
    autoSequencePanel: {
      create: () => panel.mount(),
      show: () => panel.mount()
    }
  }
});
