# 2D → 3D diagrams with Claude Code

Turn a flat 2D architecture or flow diagram (SVG) into an isometric 3D diagram, using a Claude Code
**agent** and **skill** that ship with this repository. There's nothing to install beyond Claude Code and
Python 3.10+.

| 2D input (`source/`) | 3D output (`destination/`) |
|----------------------|----------------------------|
| ![2D source](source/agentic-architecture-2d.svg) | ![3D destination](destination/agentic-architecture-3d.svg) |

In the 3D view:

- **Zones** become tinted platforms.
- **Components** become cubes, stacks, cylinders or icons.
- **Connections** become numbered, colour-coded flows.
- **A legend** and a "Follow the numbers" card explain each step.

Supported diagram types: layered, microservices, event-driven, data pipeline, cloud network, Kubernetes,
CI/CD, C4, integration hub and sequence.

## Prerequisites

- [Claude Code](https://claude.com/claude-code)
- Python 3.10+ on your `PATH` as `python3` (the script uses only the standard library)
- Optional: [`uv`](https://docs.astral.sh/uv/) or `pip install cairosvg`, which the agent uses to render
  PNG previews for visual review

## Convert a 2D image to 3D

1. **Clone the repository and open it in Claude Code:**

   ```bash
   git clone https://github.com/tcsatheesh/3dimages.git && cd 3dimages
   claude
   ```

   Claude Code picks up the agent and skill from `.claude/` automatically.

2. **Add your diagram** to `source/`, named `<name>-2d.svg`, for example `source/payments-2d.svg`.
   The input must be an **SVG** with boxes, text and arrows, as exported from draw.io, Excalidraw,
   Figma, Visio or similar. Raster images (PNG/JPG) aren't supported.

3. **Ask Claude to convert it:**

   ```text
   Use the diagram-3d-converter agent to convert source/payments-2d.svg to 3D
   ```

   Other requests that work:
   - `Convert every diagram in source/ to 3D`
   - `Make an isometric version of source/payments-2d.svg`

4. **Collect the result** from `destination/`:
   - `<name>-3d.svg`: the 3D diagram. Open it in a browser or VS Code.
   - `<name>.scene.json`: the editable 3D scene. To tweak the result, ask Claude for changes
     (for example "make the database a cylinder" or "move the badge for step 3") and it will edit the
     scene and re-render it.

The agent will:

1. list everything in the 2D diagram (the content contract);
2. pick a layout for the diagram type;
3. draft the 3D scene and refine it;
4. re-render until the automatic layout check is clean;
5. review a preview image;
6. report how each 2D element maps to 3D.

It never modifies files in `source/` and never adds components that aren't in your diagram.

## Use the script without Claude

The engine is a single standard-library script. Run it from the repository root:

```bash
G=.claude/skills/svg-2d-to-3d/scripts/generate_3d.py

python3 $G convert source/payments-2d.svg        # draft a scene if missing, then render to destination/
python3 $G convert                               # every SVG in source/
python3 $G inventory source/payments-2d.svg      # what the 2D diagram contains
python3 $G render destination/payments.scene.json --strict   # re-render after editing the scene
uv run --with cairosvg python3 $G preview destination/payments-3d.svg -o /tmp/preview.png
python3 $G icons -o /tmp/icons.svg               # built-in icon catalogue
```

The first draft is an automatic first pass and usually looks crowded. The agent's refinement step is
what makes it clean; see the [scene format](.claude/skills/svg-2d-to-3d/references/scene-spec.md) to do
it by hand.

`convert` never overwrites an existing scene, so your edits are safe. Pass `--redraft` to start over.

## What's in this repository

| Path | What it is |
|------|------------|
| [.claude/agents/diagram-3d-converter.md](.claude/agents/diagram-3d-converter.md) | The subagent that runs the whole conversion. |
| [.claude/skills/svg-2d-to-3d/](.claude/skills/svg-2d-to-3d/SKILL.md) | The skill: workflow, design rules, the script and references ([scene spec](.claude/skills/svg-2d-to-3d/references/scene-spec.md), [style guide](.claude/skills/svg-2d-to-3d/references/style-guide.md), [layout patterns](.claude/skills/svg-2d-to-3d/references/layout-patterns.md)). |
| [.claude/settings.json](.claude/settings.json) | Pre-approves the converter script so the agent can run it without permission prompts. |
| `source/` | 2D inputs (`<name>-2d.svg`). |
| `destination/` | Generated scenes and 3D SVGs. |

## Troubleshooting

- **The agent isn't listed:** start `claude` from the repository root, and run `/agents` to check it
  loaded.
- **`python3: command not found`:** install Python 3.10+ and make sure `python3` is on your `PATH`.
- **No white halo behind labels in PNG previews:** cairosvg doesn't support `paint-order`. Browsers and
  VS Code draw it correctly.
- **"objects share no x or y range" warning:** align the two objects so they overlap in `x` or `y`, or
  give the flow `via` / `points`.
- **"face text is hidden behind …":** leave a gap of at least the front object's height between objects
  one behind the other, or use `"faceSide": "left"`.
