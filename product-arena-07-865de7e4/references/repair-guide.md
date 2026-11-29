# LaTeX diagnosis and minimal-repair guide

Use `build_report.json` for a compact diagnosis and consult targeted line ranges in `build.log` or the final engine `main.log`. `role="root_candidate"` is a prioritization heuristic, not proof of causality. Fatal `emergency stop`, `no output PDF`, and driver messages are commonly cascades. The non-halting build can expose several independent errors, but an unresolvable input file can still force TeX to stop.

## Diagnosis order

1. Confirm the selected main file, engine, template class, and working directory against the task. After `configure`, use the refreshed `inspection.json`; for a nested root, `\graphicspath` entries are relative to that root's directory under `latexmk -cd`.
2. Resolve missing local files, classes, packages, fonts, and executables before downstream macro errors.
3. Group identical diagnostics by file and line; repair independent root candidates in source order.
4. Rebuild after a coherent patch. Do not repeat a failed strategy more than twice without new evidence.
5. After compilation, resolve remaining undefined references/citations and substantive layout warnings, then inspect the rendered PDF.

## Common classes of failure

| Code or symptom | Check | Minimal justified action |
|---|---|---|
| `missing_class` | Is the supplied class in another input directory? Does `kpsewhich name.cls` find the exact required version? | Preserve the intended class. Add the supplied template files to the editable project or record the missing dependency. Never substitute `article` silently. |
| `missing_package` | Check local project paths, spelling, and `kpsewhich name.sty`. Determine which macro actually needs it. Use `inspection.json` to find the declaration line: the engine may instead report the later `\begin{document}` line where it stops. | Use an existing supplied package or add a standard package only when its documented purpose matches. Do not rename an unrelated package or create an empty `.sty`. If installation is unavailable, report the blocker. |
| Missing font / fontspec error | Confirm the required engine and exact font name with `fc-list`/`fc-match` when available. | Use the task-specified engine and font. A substitute font requires task permission or an explicit uncertainty/change record. |
| `undefined_control_sequence` | Read the macro shown at the reported line and the package load order. | Correct a typo or load the appropriate package; preserve macro semantics. `\eqref`, for example, normally comes from `amsmath`. Never define a dummy no-op macro. |
| `missing_math_mode` | Inspect whether the source uses math symbols, subscripts, or superscripts in text. | Add the mathematically correct math environment or text command; do not wrap whole paragraphs indiscriminately. |
| `double_subscript`, `double_superscript` | Determine the intended indices from surrounding notation or source evidence. | Group indices explicitly, such as `x_{i_1}`, only when that is the intended meaning. Otherwise flag ambiguity. |
| `extra_alignment_tab`, `misplaced_noalign` | Count logical cells against the column specification; inspect `\multicolumn`, `\\`, and booktabs rules. | Repair the column specification or cell grouping without moving values to different row/column meanings. |
| `overfull_box` in a table | Measure the rendered table and column contents; check whether the template permits `tabularx`, `longtable`, or adjustable `p{}` columns. | Change widths, wrapping, alignment, or page-spanning structure as appropriate. Avoid `\resizebox` or tiny fonts that merely hide overflow. |
| Undefined `\\ref`/`\\eqref` | Let `latexmk` finish its passes; then match the exact label near the referenced equation/table/section. | Correct a key typo or restore the intended label. Do not create an unrelated label merely to remove the warning. |
| Undefined citation | Match the citation to actual supplied `.bib`/`.bbl`/`.bibitem` evidence and bibliography style. | Correct an existing key or add a fully source-supported entry requested by the task. Never invent DOI, author, title, year, volume, or pages. |
| Repeated rerun warnings | Inspect `.aux`, bibliography backend, and package interactions; verify the final engine log, not earlier console passes. | Allow the required TeX/BibTeX/Biber passes. Record non-convergence as a blocker rather than declaring success from a stale PDF. |
| Package-option or load-order clash | Identify the first package pair and the macro/option involved. | Remove duplicate loading or use documented order/options. Avoid adding another package to mask the clash. |
| Permission denied | Identify the exact path and operation. | Write only to authorized work/output directories; do not modify `/input` or claim that a write succeeded. |
| Missing executable | Check `latexmk`, selected engine, and required bibliography tool with `command -v`. | Use the documented preinstalled path if available. Otherwise record an environment blocker and retain partial editable output. |
| Timeout | Read the last actual log lines and distinguish an infinite loop from a slow but finite build. | Reduce unnecessary diagnostic passes, not required bibliography passes. Kill only the helper-owned process group; save partial results and report the timeout. |

## Formula, table, and bibliography fidelity

Compilation checks syntax, not meaning. For every changed equation, compare variable names, Greek letters, fonts, subscripts/superscripts, operators, units, equation number, and references with the source. For tables, bind each value to its row and column; the presence of the same number elsewhere in the table is not validation. For references, compare authors, title, venue, year, and identifier only when the supplied material reports them.

Preserve negative, null, and unfavorable results. Do not upgrade preliminary evidence to a firm conclusion. If source materials conflict, retain both versions and record the conflict in `uncertainties`.

## Build and interpretation limits

- `build.log` includes all `latexmk` passes; the final delivered `.engine.log` determines unresolved warnings. Earlier undefined citations can be transient. Use `rule_runs`/`passes_by_rule` to verify actual engine, BibTeX/Biber, and converter runs; never assume that three TeX passes are always sufficient or that a bibliography tool ran. A new build attempt deletes the prior main PDF, preview, and `rendered.txt`; after failure, diagnose the current report/log rather than reading an old extracted text file.
- Static reference and dependency checks cover common brace-based commands, not arbitrary TeX macros. After a verified clean build, unmatched static-only findings are retained as warnings rather than used as false proof of failure.
- `rebuild.sh` records the selected engine and command but does not claim byte-identical PDFs across different TeX distributions, package/font versions, timestamps, or locales.
- Project `.latexmkrc` files and shell-escape-dependent packages can execute external commands. Inspect them before use; do not enable shell escape or run downloaded installation scripts merely to force completion.
