# Scene JSON reference

A scene describes the 3D picture in **world units**. The renderer projects it isometrically:

```
screenX = originX + (x + y) · cos30 · scale
screenY = originY + (y − x) · 0.5   · scale − z · scale
```

- `x` runs up-right on screen; use it for the main left→right flow of the 2D diagram.
- `y` runs down-right; it plays the role of 2D "down".
- `z` runs up.

A convenient first mapping is `world = 2D px / 60`, which is what `inventory` and `draft` use.
Then re-proportion the objects. Keys starting with `_` are ignored, so use them for notes such as `_todo`.

## Top level

| Key | Type | Notes |
|-----|------|-------|
| `canvas` | object | `width` (default 1600), `scale` (px per unit, or `"auto"`), `origin` (`[x, y]` or `"auto"`), `legendTop` (px, optional), `background` (`"gradient"` or a colour) |
| `title`, `subtitle`, `stamp` | string | Header text. The stamp is small grey text at the top right. |
| `flowStyles` | object | Overrides or new styles: `{ "name": { "colour", "width", "dash", "label" } }` |
| `plates` | list | Zones (see below) |
| `objects` | list | Components (see below) |
| `flows` | list | Connections (see below) |
| `labels` | list | Leader labels (see below) |
| `steps` | list | `{ "style", "text" }`, one per badge, in badge order |
| `stepsTitle` | string | Default `"Follow the numbers"` |
| `notes` | object | `{ "title": "Why it matters", "items": [up to 4 short strings] }` |
| `legend` | list | Style names to show. Default: every style used by a flow, in first-use order. |
| `importSymbols` | list | `[{ "file": "icons.svg", "ids": ["icon-x"] }]`. Embeds `<symbol>` icons from another SVG; use them as `"icon": "#icon-x"`. The path is relative to the scene file. |

With `scale` and `origin` set to `auto`, the scene is centred horizontally and placed below the title.
Set both explicitly only when you need pixel-exact control.

## Hues

Hue names: `neutral`, `slate`, `blue`, `sky`, `lavender`, `violet`, `mint`, `green`, `teal`, `amber` and
`rose`. You can also give a `#RRGGBB` accent colour. Plates, cubes, stacks and cylinders derive all
their face shades from the hue.

## Plates (zones)

```json
{ "id": "backend", "x": [20, 27], "y": [0, 10], "hue": "mint", "label": "BACKEND · DATA",
  "sublabel": "hosted separately", "z": 0, "thickness": 0.3, "labelSide": "front", "labelAt": [20.4, 9.65] }
```

- **Nested zones:** a nested zone is a second plate with `z` raised by 0.22 per level and
  `thickness: 0.22`.
- **Label position:** `labelSide` is `front` (along the `y = y1` edge) or `left` (along the `x = x0`
  edge). Use `left` when arrows cross the front edge.
- **Label start:** `labelAt` moves the start of the label. The checker reports a label that is longer
  than its edge.

## Objects (components)

Every object has `id`, `type`, `hue` (default `neutral`, which draws white cubes), `z`, `icon`, and
optionally `iconSize`, `iconColour` and `iconAt: [x, y]`.

| Type | Geometry keys | Extra keys | Use for |
|------|---------------|------------|---------|
| `cube` (default) | `x: [x0, x1]`, `y: [y0, y1]`, `h` | `face: [title, sub]`, `faceSide` (`right` \| `left`), `topText`, `topTextAt`, `deck` (count of stacked copies) | services, apps, gateways (a long low cube with `topText` works as a bar), replicas (`deck`) |
| `stack` | `x`, `y` | `layers: [bottom … top]`, `layerHeight` (default 0.5) | the hero component, layered runtimes, platform layers |
| `cylinder` | `at: [x, y]`, `r`, `h` | (none) | databases, caches, storage, data lakes |
| `icon` | `at: [x, y]`, `r` (footprint, default 0.45) | `iconSize` (default 46) | people, actors, external systems, the internet |

- `face` text goes on the front-right face by default: a bold title plus an optional smaller sub-line.
- Leave a gap of at least the front object's height between objects one behind the other along `y`.
- Built-in icons (run `generate_3d.py icons` to see them): `agent`, `api`, `catalog`, `chat`, `cloud`,
  `customer`, `database`, `document`, `email`, `evaluation`, `flowchart`, `function`, `gateway`,
  `globe`, `lock`, `mcp`, `mobile`, `models`, `monitoring`, `queue`, `router`, `search`, `server`,
  `shield`, `sparkle`, `tools`, `users`, `voice`, `web`, `whatsapp`.

## Flows (connections)

```json
{ "from": "api", "to": "orders", "style": "request", "badge": 2,
  "badgeAt": 0.5, "both": false, "head": true, "text": "HTTPS", "textAt": 0.5 }
```

**Auto-routing.** When the two objects share an `x` or `y` range, the arrow is straight. It leaves the
source's top edge or front face and lands on a visible face or the top of the target:

| Direction | Starts at | Lands on |
|-----------|-----------|----------|
| `+x` | source top edge | target left face |
| `−x` | source left face | target top edge |
| `+y` | source front face | target top-back edge |
| `−y` | source top-back edge | target top face, just behind its front edge (past any face text) |

- **Vertical flows:** objects stacked on different levels with overlapping footprints get a vertical
  arrow.
- **Cross position:** `cross` (0–1 along the shared range) or `crossAt` (an absolute world value) moves
  the crossing point.
- **Heights:** `startZ` and `endZ` override the start and end heights.
- **Explicit paths:** `via: [[x, y, z], …]` adds bend points; `points: [[x, y, z], …]` replaces the
  route entirely.
- **Arrowheads:** `both: true` draws arrowheads at both ends; `head: false` draws a plain line.
- **Badges:** `badge` is an integer drawn on the line at `badgeAt` (fraction of the length). Number the
  badges in request order and give each one a step.
- **Flow text:** `text` is a short protocol or data label (for example `gRPC` or `orders`) drawn beside
  the line. Keep it to one or two words; use steps for sentences.

**Built-in styles:**

| Style | Colour | Dashed | Meaning |
|-------|--------|--------|---------|
| `request` | blue | no | request / reply |
| `model` | purple | no | model call / delegation |
| `tool` | green | no | tool call |
| `write` | green | no | write |
| `read` | green | yes | read |
| `event` | amber | no | event / export |
| `telemetry` | amber | yes | traces, metrics, evaluation |
| `handoff` | red | yes | hand-off to another system |
| `secondary` | grey | yes | alternative path |

Override a built-in style's `label` (its legend text) or `colour` in `flowStyles`, or add your own style.

## Labels (leader labels)

```json
{ "target": "orders", "at": "top-left", "dx": -40, "dy": -60, "align": "end",
  "title": "Orders service", "lines": ["creates and tracks orders"] }
```

- **Anchor:** `target` plus `at` (`auto`, `top`, `top-left`, `top-right`, `top-back`, `top-front`,
  `left-face`, `right-face`, `right-face-low`), or an explicit `anchor: [x, y, z]`.
- **Placement:** `dx`/`dy` are pixel offsets from the anchor to the label. `align` is `end` (label on
  the left), `start` (label on the right) or `middle` (label centred above or below).
- **Leader line:** `leader: false` drops the line and dot and places the text at `dx`/`dy`.

## Layout checks reported by `render`

The checker reports:

- labels overlapping objects, icons, other labels, badges, plate titles or face text;
- leader lines crossing labels, face text or plate titles;
- flows crossing face text, plate titles or labels;
- badges overlapping each other or text;
- face text wider than its face, or hidden behind an object in front;
- icons drawn over an object that stands in front of them;
- plate titles longer than their edge;
- objects intersecting in 3D;
- flows too short for their badge, or badges sitting on an arrowhead;
- anything outside the canvas, inside the title band, or overlapping the legend;
- unknown keys and icons.

## Minimal complete example

```json
{
  "canvas": { "width": 1600, "scale": "auto", "origin": "auto" },
  "title": "Online shop — 3D view",
  "subtitle": "Customers reach services through a gateway; services own their data",
  "plates": [
    { "id": "edge", "x": [0, 5], "y": [0, 8], "hue": "neutral", "label": "EDGE" },
    { "id": "services", "x": [6, 15], "y": [0, 8], "hue": "lavender", "label": "SERVICES" },
    { "id": "data", "x": [16, 21], "y": [0, 8], "hue": "mint", "label": "DATA" }
  ],
  "objects": [
    { "id": "shoppers", "type": "icon", "at": [0.9, 4.0], "icon": "users" },
    { "id": "gateway", "x": [3.0, 4.4], "y": [1.0, 7.0], "h": 1.0, "hue": "amber", "icon": "gateway", "iconAt": [3.7, 1.9],
      "topText": "GATEWAY", "topTextAt": 3.2 },
    { "id": "orders", "x": [7.0, 10.4], "y": [0.8, 2.6], "h": 1.2, "hue": "lavender", "icon": "api", "face": ["Orders", "REST API"] },
    { "id": "catalog", "x": [7.0, 10.4], "y": [4.6, 7.0], "h": 1.2, "hue": "lavender", "icon": "catalog", "deck": 3,
      "face": ["Catalog", "3 replicas"] },
    { "id": "events", "x": [12.4, 14.2], "y": [0.8, 7.0], "h": 0.6, "icon": "queue", "iconAt": [13.3, 1.8],
      "topText": "EVENTS", "topTextAt": 3.0 },
    { "id": "orders-db", "type": "cylinder", "at": [18.2, 2.4], "r": 1.0, "h": 1.3, "hue": "mint", "icon": "database", "iconSize": 28 },
    { "id": "catalog-db", "type": "cylinder", "at": [18.2, 6.0], "r": 1.0, "h": 1.3, "hue": "mint", "icon": "database", "iconSize": 28 }
  ],
  "flows": [
    { "from": "shoppers", "to": "gateway", "style": "request", "badge": 1, "badgeAt": 0.6, "text": "HTTPS", "textAt": 0.2 },
    { "from": "gateway", "to": "orders", "style": "request", "badge": 2 },
    { "from": "gateway", "to": "catalog", "style": "request" },
    { "from": "orders", "to": "events", "style": "event", "badge": 3 },
    { "from": "events", "to": "orders-db", "style": "write", "badge": 4 },
    { "from": "catalog", "to": "events", "style": "event" },
    { "from": "events", "to": "catalog-db", "style": "write" }
  ],
  "labels": [
    { "target": "orders", "at": "top-left", "dx": -40, "dy": -60, "title": "Orders service", "lines": ["creates and tracks orders"] },
    { "target": "catalog-db", "at": "top-right", "dx": 50, "dy": -20, "align": "start", "title": "Catalog database",
      "lines": ["products and prices"] }
  ],
  "steps": [
    { "style": "request", "text": "Shoppers reach the shop over HTTPS through the gateway." },
    { "style": "request", "text": "The gateway routes each call to the owning service." },
    { "style": "event", "text": "Services publish domain events instead of calling each other." },
    { "style": "write", "text": "Consumers write the changes to each service's own database." }
  ],
  "notes": { "items": ["Each service owns its data", "Events decouple services"] }
}
```
