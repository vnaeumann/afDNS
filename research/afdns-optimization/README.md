# afDNS optimization research

Topic: optimizing the afDNS reference implementation in `../../impl/`.

The outline is based on the measured bottlenecks in
[`../../impl/experiments/RESULTS.md`](../../impl/experiments/RESULTS.md):
SQLite single-writer contention, Python/GIL concurrency, search without FTS,
MCP request overhead, Ed25519/JWS cost, revocation propagation, cache layers,
schema growth, deployment topology, and benchmark methodology.

## Files

- [`outline.yaml`](outline.yaml) — research items and execution config.
- [`fields.yaml`](fields.yaml) — output contract for every item.
- `results/*.json` — one structured result per item.
- `report.md` and the PDF — rendered after the deep-research batch.

## Method

Ten web-search agents ran in parallel, one item each, on
`ollama-cloud/deepseek-v4.1-flash:1017`. Each result passed:

```bash
python ~/.claude/skills/research/validate_json.py \
  -f fields.yaml -j results/<item>.json
```

All ten results validate at 15/15 fields. The report is rendered with the
generic fields renderer:

```bash
python3 /mnt/c/Users/venkat/projects/pdf_maker/pdf.py fields . --md
```

Outputs: [`report.md`](report.md) and [`report.pdf`](report.pdf).

## Ground rules

- Measurements and claims from `RESULTS.md` are the baseline; external numbers
  are labeled as evidence, not as this machine's results.
- Recommendations must name the exact file or module under
  `../../impl/src/afdns/`.
- Do not weaken signature, digest, audience, or proof-of-possession rules to
  gain throughput.
- Every recommendation states its expected gain, trade-off, risk, and the
  experiment that would accept or reject it.
