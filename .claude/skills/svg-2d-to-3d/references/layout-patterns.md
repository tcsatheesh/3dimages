# Layout patterns by diagram type

Pick the pattern closest to the 2D diagram. A diagram may mix patterns, for example a layered
architecture whose data tier is a pipeline. In every pattern the main reading direction runs along world
`+x` (screen up-right), and secondary "depth" runs along `+y` (screen down-right).

## 1. Layered / n-tier (columns or bands)

*Channels → API → application → data; presentation → business → persistence.*

- **Zones:** one plate per layer, side by side along `x`, all the same depth `y`.
- **2D horizontal bands:** if the 2D draws layers as horizontal bands stacked top-to-bottom, still lay
  the plates out along `x`, because the request direction matters more than the 2D orientation.
- **Fan-in:** when many items connect to one entry point, use a gateway bar that spans the whole depth
  of its plate.
- **Nested platform services:** put them on a raised inner plate at the back of their layer, and the
  callers in front, so arrows run `−y` (up-left).

## 2. Microservices / domain services

- **Domains:** one plate per bounded context, or per team.
- **Services:** cubes; scaled-out services use `deck: 3`; each service's own database is a cylinder just
  behind it (`−y`) or after it (`+x`).
- **Edge:** a gateway bar at the front of the services plate; shared infrastructure (identity,
  observability) sits on its own neutral plate.

## 3. Event-driven / pub-sub / streaming

- **Broker:** a long low cube (`h` about 0.6) with `topText` ("EVENTS", "KAFKA") lying across the scene
  along `y`.
- **Producers and consumers:** producers sit in front of the broker (`−x` side), consumers behind it
  (`+x` side).
- **Flows:** use `event` style for publish and subscribe, and `write` / `read` for storage.

## 4. Data pipeline / ETL / analytics / ML

- **Stages:** one plate per stage along `x` (ingest → process → store → serve).
- **Primitives:** batch jobs as cubes with the `function` icon; storage zones (raw, curated,
  warehouse) as cylinders; scheduled or replicated workers as decks.
- **Flows:** `event` style for batch movement, `read` / `write` for storage access. Put schedule details
  in labels ("nightly 02:00").

## 5. Cloud network topology (region › network › subnet)

- **Zones:** nested plates, one per containment level: region at `z 0`, virtual network at `z 0.22`,
  subnet at `z 0.44`, each inset by 0.5–0.8 units.
- **Resources:** cubes inside subnets; load balancers and gateways as bars on the edge of the network
  plate.
- **Outside the plates:** internet, users and on-premises sites are `icon` objects (`cloud`, `users`,
  `server`). Peering and VPN links use `secondary` or `handoff` style.

## 6. Kubernetes / container platform

- **Zones:** the cluster is a plate; namespaces are raised inner plates.
- **Primitives:** deployments are decks (replicas), ingress is a bar at the cluster edge, and stateful
  sets are cylinders or decks with the `database` icon. Node pools can be a `stack` with one layer per
  pool.

## 7. CI/CD and release pipelines

- **Stages:** one plate per stage along `x` (build → test → staging → production). Optionally terrace
  them by raising each plate's `z` a little more (0, 0.3, 0.6…) to show promotion.
- **Primitives:** jobs as cubes, artefact stores as cylinders.
- **Flows:** `request` style for promotion, `secondary` for manual approval gates.

## 8. C4 context / container diagrams

- **The system:** one large lavender plate.
- **Containers:** cubes, plus cylinders for databases.
- **People:** `icon` objects with the `users` icon, outside the system plate.
- **External systems:** neutral cubes on a separate plate, or `icon` objects (`cloud`).

## 9. Hub-and-spoke / integration landscape

- **Hub:** the integration hub, bus or iPaaS is a `stack` or large cube in the middle of the scene.
- **Spokes:** cubes placed on the four sides of the hub (`+x`, `−x`, `+y`, `−y`) so every route stays
  straight. Group spokes by kind on separate plates (SaaS, internal, partners).

## 10. Stacked platform layers ("layer cake")

- **Small cakes:** for single-column cakes (hardware → OS → runtime → app) use one `stack` per column,
  with one named layer per level.
- **Wide layers:** for layers that hold many components, use terraces. Put plates at successive `y`
  bands, each raised a little more in `z` (0, 0.6, 1.2…), so higher layers stay visible behind lower
  ones.
- **Flows between layers:** these get vertical arrows automatically when the footprints overlap.

## 11. Sequence diagrams

- **Lifelines:** each participant becomes an object in one row along `x`, in lifeline order. Users are
  `icon` objects; services are cubes; data stores are cylinders.
- **Messages:** each message becomes a flow with a badge, in time order, and its step text says what
  is sent. Fold a request and its response into one flow with `both: true`.
- **Too many messages:** above about 12 messages, keep the sequence diagram in 2D and convert only the
  participants view.

## 12. Flowcharts and decision trees

These usually read better in 2D. If you convert one, steps become cubes along `x`, decisions become
small neutral cubes with the `flowchart` icon, and the branch labels go in flow `text` ("yes", "no").

## Mapping cheat-sheet

| 2D | 3D |
|----|----|
| Group, zone, swimlane, boundary | `plate`; raise nested ones by 0.22 per level |
| Heading above a row of boxes, with no frame | `plate` named after the heading |
| Box | `cube` |
| Cylinder or "DB" box | `cylinder` |
| Person or stick figure | `icon` object with the `users` icon |
| Cloud shape or external system | `icon` object with the `cloud` icon, or a neutral cube |
| Many identical boxes | one `cube` with `deck` |
| Bus or trunk line joining many boxes | one bar cube, or one flow per source |
| Two-way arrow | flow with `both: true` |
| Arrow label (protocol or payload) | flow `text` |
| Arrow description or numbered note | step |
| Legend | generated automatically from flow styles |
| Note box, principles, benefits | `notes` (up to 4) or steps |
