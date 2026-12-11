# Diagrams

Three views of the afDNS architecture:

- [`afdns-architecture.html`](afdns-architecture.html) — self-contained interactive Archify diagram. Good for reading and presenting.
- [`afdns-implementation.html`](afdns-implementation.html) — reference-implementation module map: MCP, HTTP, registry, crypto, SQLite, audit.
- [`afdns-floorplan.drawio`](afdns-floorplan.drawio) — editable draw.io floorplan, seven pages. Good for editing and export.
- [`afdns-architecture.json`](afdns-architecture.json) — Archify source. Edit this, not the HTML.
- [`afdns-implementation.json`](afdns-implementation.json) — source for the implementation map.
- [`png/`](png/) — 2400 px PNG exports of pages 1–6; page 7 has no export yet.

## Draw.io pages

| Page | File | Covers |
|---|---|---|
| 1 | `01-system-context.png` | Organizations, control plane, direct data plane |
| 2 | `02-control-plane.png` | Functional planes: ingress, trust, discovery, consent, authorization, audit |
| 3 | `03-publish-resolve.png` | Publish, verify, index, search, resolve |
| 4 | `04-memo-grant-connect.png` | Memo, acceptance, grant issuance, direct connection |
| 5 | `05-revoke-delist.png` | Revocation, signed-list propagation, delisting, audit |
| 6 | `06-deployment-trust.png` | Edge tier, write leader, read replica, root trust, tenant deployments |
| 7 | `07-reference-implementation.png` (pending) | Python modules, MCP/HTTP bindings, SQLite, measured optimization notes |

The draw.io source passes structural validation with **0 errors, 0 warnings**. The validation
score is **0** (no through-vertex routes, crossings, or overlaps). Page 7 is in the
`.drawio` source; its PNG is pending because the draw.io CLI is not installed in this environment.

The older extensionless files and `afdns-floorplan.png` in `png/` are earlier exports.
The numbered `.png` files are the current canonical set.

## Archify

Control-plane view:

- Validation: **9/9 artifact checks, 0 composition errors, 0 warnings**.
- Specification SHA-256: `d1f82d050161b3f62c01b6dea211124ccb174018c95dcbe02dd33ef299ed2b71`
- Artifact SHA-256: `b966a200fa8a5761cac73fe4bdb65d420ef7e99be5f2bed761ff43ec00f351a8`
- Artifact size: 817,219 bytes
- Browser check for this revision: not run; Chrome/Chromium is unavailable in
  the build environment. The checked-in `afdns-architecture.visual-check.*`
  sidecars were captured for the previous artifact and are stale evidence.
- Perceptual review: the previous revision passed at 1440×900, 1600×1000,
  1920×1080, and 2048×1320. Re-run `visual-check` after the card update.

Implementation map:

- Validation: **9/9 artifact checks, 0 composition errors, 0 warnings**.
- Specification SHA-256: `e74dce26994a617eb38cd0910ecf2812fd79a990c47e1d323f2ca65f6a3d3c12`
- Artifact SHA-256: `dc6b09fb452e9afb021d0fe10b732bb6b75f48c117d47a647a224739baaf3193`
- Artifact size: 809,315 bytes
- Browser check: not run; deterministic delivery passed in an environment
  without Chrome/Chromium. The skipped receipt is
  [`afdns-implementation.visual-check.json`](afdns-implementation.visual-check.json).

## Regenerate

Archify (run from the Archify skill directory, or use the full path to
`archify.mjs`):

```bash
node bin/archify.mjs validate architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.json \
  --quality showcase --json

node bin/archify.mjs validate architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-implementation.json \
  --quality showcase --json

node bin/archify.mjs deliver architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.json \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.html \
  --quality showcase --json

node bin/archify.mjs deliver architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-implementation.json \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-implementation.html \
  --quality showcase --json
```

Draw.io PNGs (page number 1–6):

```bash
drawio -x -f png --width 2400 --border 20 --theme light \
  -p 1 -o diagrams/png/01-system-context.png diagrams/afdns-floorplan.drawio
```

The `.drawio` file is the editable source. Exporting a page does not modify it.
