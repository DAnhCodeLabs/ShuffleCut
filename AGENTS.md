# ShuffleCut

Two independent products share one name and the same editing rules. Neither may import or launch the other.

- `davinci/`: Python/Tk tool that runs inside DaVinci Resolve. Read `davinci/AGENTS.md`.
- `premiere/`: UXP panel that runs inside Adobe Premiere Pro. Read `premiere/AGENTS.md`.

Rules for both:

- The project root holds exactly these two folders. Everything a product needs (runtime, dependencies, data, logs, docs) stays inside its own folder. Do not install packages globally or write to AppData.
- The only files allowed outside are the ones the host insists on: Resolve's `ShuffleCut.py` menu pointer, and Adobe's own plugin registration.
- Editing rules: trim 1 second at both ends, reject what is then under 5 seconds, keep under 20 seconds whole, split the rest evenly into 10–20 second chunks, then shuffle all outputs together. Two outputs from the same source never touch. Fail before writing when that is impossible. At most 2,000 outputs.
- The user picks an existing empty Timeline/Sequence. Never create, delete or save one, and never auto-save the project. A failed or cancelled write is rolled back.
- Both products share one interface: the same dark tokens, block order, wording and button behavior (`davinci/src/shufflecut/presentation/theme.py` and `premiere/public/styles.css`). Change them together. Everything fits on one screen: no scrollbars, no dialogs, no clipped or overlapping text. Long lists are paged and long text is shortened with "…"; the full text goes to the log.
- Tests use fake hosts. Never claim live Resolve or Premiere compatibility from them, and never run a live write in a user's real project.
- Git remote: `https://github.com/DAnhCodeLabs/ShuffleCut` (public). Never commit runtimes, build output, logs, user media or personal data. Commit or push only when asked.
