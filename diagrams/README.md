# Diagrams

Two views of the afDNS architecture:

- [`afdns-architecture.html`](afdns-architecture.html) — self-contained interactive Archify diagram. Good for reading and presenting.
- [`afdns-floorplan.drawio`](afdns-floorplan.drawio) — editable draw.io floorplan, six pages. Good for editing and export.
- [`afdns-architecture.json`](afdns-architecture.json) — Archify source. Edit this, not the HTML.
- [`png/`](png/) — 2400 px PNG exports of the six draw.io pages.

## Draw.io pages

| Page | File | Covers |
|---|---|---|
| 1 | `01-system-context.png` | Organizations, control plane, direct data plane |
| 2 | `02-control-plane.png` | Functional planes: ingress, trust, discovery, consent, authorization, audit |
| 3 | `03-publish-resolve.png` | Publish, verify, index, search, resolve |
| 4 | `04-memo-grant-connect.png` | Memo, acceptance, grant issuance, direct connection |
| 5 | `05-revoke-delist.png` | Revocation, signed-list propagation, delisting, audit |
| 6 | `06-deployment-trust.png` | Edge tier, write leader, read replica, root trust, tenant deployments |

The draw.io source passes structural validation with **0 errors, 0 warnings**. The validation
score is **0** (no through-vertex routes, crossings, or overlaps).

The older extensionless files and `afdns-floorplan.png` in `png/` are earlier exports.
The numbered `.png` files are the current canonical set.

## Archify

- Validation: **9/9 artifact checks, 0 composition errors, 0 warnings**.
- Specification SHA-256: `01025dec696e778b714dca1b8b763c471baabba31531d899e93734a30c8929e7`
- Artifact SHA-256: `e8d77216c4ed8a7dde39a6abf6e40b3e7f4076279ecb43344fde4779ff2d2f4a`
- Artifact size: 817,159 bytes
- Browser check: containment passes at 1440×900, 1600×1000, 1920×1080, and
  2048×1320; readability, viewer chrome, and capture checks pass.
- Screenshots and the receipt are the `afdns-architecture.visual-check.*` files.
- Perceptual review: the 1440×900 light/dark and 2048×1320 light captures were
  inspected; all cards fit and no labels or edges are clipped. The tool’s receipt
  still marks perceptual review pending because it does not record human review.

## Regenerate

Archify:

```bash
node bin/archify.mjs validate architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.json \
  --quality showcase --json

node bin/archify.mjs deliver architecture \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.json \
  /mnt/c/Users/venkat/projects/afdns/diagrams/afdns-architecture.html \
  --quality showcase --json
```

Draw.io PNGs (page number 1–6):

```bash
drawio -x -f png --width 2400 --border 20 --theme light \
  -p 1 -o diagrams/png/01-system-context.png diagrams/afdns-floorplan.drawio
```

The `.drawio` file is the editable source. Exporting a page does not modify it.
