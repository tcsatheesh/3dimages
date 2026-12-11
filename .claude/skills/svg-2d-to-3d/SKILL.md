---
name: svg-2d-to-3d
description: Convert any flat 2D architecture or flow diagram (SVG) into an isometric 3D SVG in one consistent house style. Zones become tinted platforms, components become cubes, layered stacks, cylinders or standing icons, connections become numbered colour-coded flows, and the result gets a legend and a "Follow the numbers" card. Works for layered, microservice, event-driven, data-pipeline, cloud-network, Kubernetes, CI/CD, C4, integration and sequence diagrams. Use when asked to make a 3D, isometric or "layered" version of a diagram, or to restyle an SVG architecture diagram. Bundles generate_3d.py (inventory, draft, render with automatic layout checks, preview).
---

# 2D → 3D isometric diagrams

Turn a flat SVG diagram into an isometric 3D SVG without losing any content. The work is done by
[generate_3d.py](./scripts/generate_3d.py) (Python 3.10+, standard library only). You write a small
**scene JSON** that places every element in 3D. The script projects it, draws it, and reports layout problems.

## Folder convention

Work inside a *diagram root* (any folder) with two sub-folders:

| Path | Contents | Who writes it |
|------|----------|---------------|
| `source/<name>-2d.svg` | the 2D input | the user. **Never modify it.** |
| `destination/<name>.scene.json` | the editable 3D scene | `draft`, then you |
| `destination/<name>-3d.svg` | the rendered 3D diagram | `render` / `convert` |

The script infers the root from a path inside `source/` or `destination/`, or uses `--root`, or falls back
to the current folder. Write preview PNGs and other scratch files to a scratch folder (for example the
system temp folder or the repository's scratch area), not to `destination/`.

## Workflow

Set `G` to the script path, for example `G=<skill-folder>/scripts/generate_3d.py`.

1. **Inventory (content contract).** Run `python3 $G inventory source/<name>-2d.svg`. It lists:
   - zones with their nesting;
   - nodes with their sub-text and world coordinates;
   - note boxes;
   - flows, resolved through bus/trunk lines, with two-way arrows marked `<->`;
   - free text.

   Read the 2D SVG as well and correct anything the heuristics missed. Every zone, node and flow in this
   list must appear in the 3D result, under the same name.
2. **Pick a layout pattern.** Match the diagram type in
   [references/layout-patterns.md](./references/layout-patterns.md), for example layered, pipeline,
   hub-and-spoke, nested network or sequence. Decide which axis the main flow follows. The default is
   2D left→right = world `+x` = screen up-right.
3. **Draft.** Run `python3 $G convert source/<name>-2d.svg`. If `destination/<name>.scene.json` is
   missing, it writes a first-pass scene from the 2D geometry, then renders it. The draft keeps the 2D
   positions, guesses icons, primitives and flow styles from names and colours, and turns each flow into
   a step.
4. **Refine the scene** (this is the real work). Edit `destination/<name>.scene.json` against
   [references/scene-spec.md](./references/scene-spec.md):
   - re-proportion objects: compact cubes, not long thin slabs; data stores as cylinders; people and
     external systems as `icon` objects; a hero component as a `stack`; replicated services as a `deck`;
   - give each flow the style that matches its meaning (request, model, tool, read, write, event,
     telemetry, handoff, secondary) and number the badges in the order a request travels;
   - write short face text (title plus an optional sub-line), leader labels for longer descriptions, one
     step sentence per badge, and up to 4 "Why it matters" notes taken from the 2D note boxes.
5. **Render and fix every issue.** Run `python3 $G convert source/<name>-2d.svg`, which keeps your scene
   and re-renders. Repeat until it prints `layout check: no issues` (`--strict` makes issues fail the
   command). Each issue names the elements involved and suggests a fix. Prefer moving labels (`dx`/`dy`),
   badges (`badgeAt`) and plate titles (`labelAt`, `labelSide`) before moving objects.
6. **Review visually.** A clean check is necessary but not sufficient. Run
   `uv run --with cairosvg python3 $G preview destination/<name>-3d.svg -o <scratch>/<name>.png`, then
   look at the whole image and at 2× crops (`--crop x,y,w,h --width 1600`) of dense areas. Check
   reading order, that arrows read the right way, balance, and empty corners. The preview omits the
   white text halo; browsers draw it.
7. **Report.** List the files written, a short table mapping 2D elements to 3D, and any deliberate
   deviation, such as merged notes or a re-routed flow.

## Design rules

- **Content contract.** Keep every 2D zone, node and flow, using the same names. Do not invent
  components. You may merge a two-way pair into one `both` flow, turn note boxes into steps or notes, and
  shorten wording on faces.
- **Projection is fixed.** True 30° isometric. World `x` runs up-right, `y` runs down-right, `z` runs up.
  Visible faces are the left face (`x = x0`), the front-right face (`y = y1`) and the top.
- **Flows land on visible surfaces.** Auto-routing does this when the two objects share an x or y range.
  Align objects so that they do; use `via` / `points` only when needed.
- **Occlusion spacing.** When one object stands in front of another along `y`, leave a gap of at least
  the front object's height, or the front object hides the back object's face text. The checker reports
  this.
- **Text sizes are fixed** (titles 15/13 px, face text 11.5/10 px). Make objects wide enough for their
  face text instead of shrinking it.
- **Colour has meaning.** Use one hue family per zone and one colour per flow style; see
  [references/style-guide.md](./references/style-guide.md).
- **Output is static SVG.** No scripts, no external fonts or images. Imported `<symbol>` icons are
  embedded.

## Commands

| Command | Purpose |
|---------|---------|
| `convert [svg ...] [--root DIR] [--redraft] [--strict]` | `source/` → `destination/`: draft the scene if it is missing, then render. Without arguments it converts every SVG in `source/`. |
| `inventory <svg> [--json] [--unit 60]` | Content contract of a 2D SVG. `--unit` sets 2D px per world unit. |
| `draft <svg> [-o scene.json] [--force]` | First-pass scene. It refuses to overwrite a refined scene unless you pass `--force`. |
| `render <scene.json> [-o out.svg] [--strict] [--debug]` | Render and run the layout checks. `--debug` overlays object ids, plate corners and axes. |
| `preview <svg> -o out.png [--width N] [--crop x,y,w,h]` | PNG for visual review. Needs `cairosvg`. |
| `icons [-o icons.svg]` | Catalogue of the built-in icons. |

## Done when

- [ ] `convert --strict` passes, printing `layout check: no issues`.
- [ ] Every inventory zone, node and flow is visible, under the same name.
- [ ] Badges run 1..N in request order and match the steps one-to-one.
- [ ] Nothing is clipped at the canvas edge; no text is hidden behind another object.
- [ ] The preview has been reviewed whole and zoomed, and looks balanced.
- [ ] The source SVG is unchanged, and outputs sit only in `destination/`.

## References

- [references/scene-spec.md](./references/scene-spec.md): every scene JSON field, with an example.
- [references/style-guide.md](./references/style-guide.md): visual rules, colours, spacing and typography.
- [references/layout-patterns.md](./references/layout-patterns.md): how to lay out 12 common diagram
  types in 3D.
