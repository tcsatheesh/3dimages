# Style guide

The house style for isometric architecture diagrams. `generate_3d.py` applies most of these rules
automatically. Keep the rest in mind when laying out a scene.

## Canvas

- **Width:** 1600 px. The height grows with the content.
- **Background:** soft vertical gradient `#FBFCFE` → `#EEF2F7`.
- **Header:** title (32 px bold) and subtitle (16 px). The optional stamp is 12.5 px grey, at the top right.
- **Order from top to bottom:** header → 3D scene → legend (one row per ~6 styles) → white card with
  "Follow the numbers" (four columns) and an optional "Why it matters" row.
- **Font:** Arial / Liberation Sans / Helvetica. No web fonts.

## Projection

True 30° isometric: world `x` runs up-right, `y` runs down-right and `z` runs up. You see three faces of
every box: left (`x = x0`, lighter), front-right (`y = y1`, darker) and top (white or lightest).
Shading comes from the hue, so never hand-pick face colours.

## Zones → plates

- **One plate per 2D zone.** Plates are 0.3 units thick and carry a soft drop shadow.
- **Hues:** pick one hue family per zone and keep the meaning consistent across diagrams:
  - `neutral` for external parties and channels;
  - `amber` for edge, API and gateway;
  - `lavender` for application and compute;
  - `blue` for platform services;
  - `mint` for data and tools;
  - `rose` for security and compliance.
- **Gaps:** leave at least 1 unit between sibling plates. A visible gap is how the diagram says
  "separately hosted".
- **Nesting:** nested zones are thinner plates raised by 0.22 per level.
- **Titles** are upper case, 13 px bold, letter-spaced, written on the plate along its front edge.
  Use the left edge (`labelSide: left`) when arrows cross the front edge. Add a `sublabel` for
  qualifiers such as "hosted separately".

## Components → solids

| 2D thing | 3D primitive |
|----------|--------------|
| Service, app, API, function | `cube` (white for neutral, tinted for zone-specific) |
| Gateway, bus, load balancer that many things connect to | long low `cube` with `topText` (a bar) |
| The component the diagram is about | `stack` of 2–4 named layers |
| Replicated or scaled-out service, many agents or workers | `cube` with `deck: 3` |
| Database, cache, storage, data lake | `cylinder` |
| People, actors, external systems, the internet | `icon` object (no box) |

- **Size:** typical cubes are 2.4–4 units wide and 1.0–1.6 units high. The hero object is the biggest
  or tallest. Keep heights in 2–3 distinct steps.
- **Icon:** one icon per object, standing on the top centre (34–44 px).
- **Text:** face text is a title (11.5 px bold) plus an optional sub-line (10 px); keep it under about
  20 characters. Longer descriptions go in leader labels.

## Flows

| Style | Colour | Line | Meaning |
|-------|--------|------|---------|
| `request` | `#0F6CBD` blue | solid | request / reply |
| `model` | `#8250DF` purple | solid | model call, delegation |
| `tool` / `write` | `#0E7A36` green | solid | tool call, write |
| `read` | green | dashed | read |
| `event` | `#B35C00` amber | solid | event, export, batch |
| `telemetry` | amber | dashed | traces, metrics, evaluation |
| `handoff` | `#D13438` red | dashed | hand-off to another system |
| `secondary` | `#7A8494` grey | dashed | alternative, legacy or optional path |

- **Shape:** arrows are 3 px with sharp arrowheads.
- **Where arrows go:** they leave the source's top edge or front face and land on a visible surface of
  the target, never on a hidden face.
- **Badges:** number them 1..N in the order a request travels. Use one badge per step, place it on the
  line, and keep it away from arrowheads.
- **Fan-in:** draw one arrow per source; badge only one of them.
- **Two-way traffic:** use one arrow with `both: true` rather than two parallel arrows.

## Labels

- **Leader labels:** title (15 px bold) plus up to 3 lines (13 px grey), with a white 4 px halo, a thin
  grey leader and a white anchor dot.
- **Placement:** put labels in empty canvas space, outside the plates where possible. Left-side labels
  are right-aligned and right-side labels are left-aligned.
- **What to label:** not every object needs a leader label. Label the ones whose face text can't carry
  the meaning.

## Spacing rules that prevent clutter

1. **Occlusion gap:** objects one behind the other along `y` need a gap of at least the front object's
   height, or its silhouette hides the back object's face text. Alternatively use `faceSide: left`.
2. **Arrow length:** a badged arrow needs at least about 70 px of free length; on screen, 1 unit along
   `x` ≈ 0.87 × scale px.
3. **Plate titles:** keep the front strip of each plate free of arrows, or move the title.
4. **Shared ranges:** align objects that are connected so they share an `x` or `y` range; the arrow
   then stays straight.

## Steps and notes

- **Steps:** one short sentence per badge (at most about 85 characters), saying who does what. Start
  each with the actor, for example "The gateway authenticates…".
- **Notes:** up to 4 benefits, principles or constraints, taken from the 2D note boxes.
