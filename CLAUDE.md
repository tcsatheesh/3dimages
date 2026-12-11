# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A shareable Claude Code project that converts 2D architecture/flow diagrams (SVG) into isometric 3D SVGs.
It is meant to work immediately after cloning, so everything lives in the standard project locations:

- `.claude/agents/diagram-3d-converter.md`: the subagent that runs the whole conversion and preloads the skill.
- `.claude/skills/svg-2d-to-3d/`: the skill (`SKILL.md` workflow + done checklist), the engine
  `scripts/generate_3d.py`, and `references/` (scene JSON spec, style guide, 12 layout patterns).
- `source/<name>-2d.svg`: user inputs. **Never modify.**
- `destination/<name>.scene.json` + `destination/<name>-3d.svg`: outputs. Nothing else goes here
  (previews go to a scratch/temp folder).

## Commands

Run from the repo root. The script needs Python 3.10+ and only the standard library. The `preview`
command also needs `cairosvg`.

```bash
G=.claude/skills/svg-2d-to-3d/scripts/generate_3d.py
python3 $G convert source/<name>-2d.svg            # draft scene if missing, then render
python3 $G inventory source/<name>-2d.svg          # content contract of a 2D SVG
python3 $G render destination/<name>.scene.json --strict [--debug]
uv run --with cairosvg python3 $G preview destination/<name>-3d.svg -o /tmp/x.png [--crop x,y,w,h]
```

There is no test suite. To check for regressions, re-render the worked example to a temp file and compare it
with the committed output:
`python3 $G render destination/agentic-architecture.scene.json -o /tmp/t.svg && cmp /tmp/t.svg destination/agentic-architecture-3d.svg`

## Architecture

There are two stages, and the scene JSON is the hand-off between them:

1. `inventory`/`draft` parse the 2D SVG and write the scene JSON. They resolve nested zones,
   headings that act as zones, bus/trunk lines and two-way arrows, then guess primitives and icons from
   names and colours.
2. `render` projects the scene to a true 30° isometric view, orders shapes so nearer ones are drawn
   last, routes flows onto visible faces, and runs the layout checks (text overlap, occlusion, clipping,
   3D intersection).

Fix layout problems in the scene JSON (`via`, `points`, `labelAt`, `badgeAt`, `anchor`) before changing
the script. `convert` never overwrites an existing scene unless you pass `--redraft`.

`.claude/settings.json` pre-approves the script commands. If you move or rename the script, update that
file, the README, `SKILL.md` and the agent.
