# ShuffleCut for DaVinci Resolve

## Layout

| Path | Role |
|---|---|
| `src/shufflecut/domain/` | Immutable models, exact frame math, chunking, scheduling, plan validation. No tkinter or Resolve |
| `src/shufflecut/application/` | Contracts, use cases, UI state machine (`controller.py`) |
| `src/shufflecut/integration/` | The only code that calls Resolve: source collection, Timeline writer and post-validation |
| `src/shufflecut/infrastructure/` | Rotating log and plan manifests in `data/` |
| `src/shufflecut/presentation/` | Passive tkinter view |
| `scripts/` | Resolve menu installer and external launcher |
| `python/` | Private CPython 3.14 with ruff and mypy, isolated by `python314._pth` |
| `data/` | Created at runtime: `logs/` (2 MB x 3), `manifests/` (newest 20) |

`dev.bat qa` runs ruff, strict mypy and all tests with `python/`. Resolve itself cannot use `python/`: its Free edition only runs scripts in-process with the Python installed on the machine, so the source must stay compatible with Python 3.10+ and the Standard Library only.

## Constraints

- Internal ranges are half-open. Only `ResolveTimelineBuilder._descriptor` converts to Resolve's inclusive `endFrame`.
- Media Pool video detection must not depend on `Video Codec` alone. Keep the keyed `GetClipProperty` fallback and warn when Timeline FPS replaces missing FPS.
- Apply re-reads sources and target and rejects stale fingerprints. It appends original Media Pool Items one at a time; each `recordFrame` is the actual end of the previous output.
- During apply only the tail of each track is read, so cost per output is constant. `_validate` then re-reads the whole Timeline: count, identity, order, source bounds, duration models, continuity and audio sync.
- Source-boundary tolerance is one Timeline frame expressed in source frames. The endpoint-distance duration model is valid only after a valid raw source read-back. Both come from live Resolve 21 evidence; do not loosen them.
- Rollback removes only items made from planned media and must leave the Timeline empty, otherwise it is reported as critical.
- Resolve calls stay on the Tk main thread. `MainWindow` handles pending events for at most 50 ms per update while busy (never plain `update()`, which can stall on a flood of paint events); every command except cancelling must stay disabled then.
- The window sizes itself from its content and drops rows on short screens. `tests/test_ui_smoke.py` checks every state for clipping at several DPI scales; extend it when adding a state.
- Native references are never serialized.
- The scheduler draws uniformly from all remaining chunks. Never go back to largest-parent-first: it put every split clip at the start of the output.
