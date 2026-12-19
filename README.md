![SEO Bulk Generator](profile-cover.svg)

# SEO Bulk Generator

[![Python tests](https://github.com/elidadutra187/seo-bulk-generator/actions/workflows/python-tests.yml/badge.svg?branch=main)](https://github.com/elidadutra187/seo-bulk-generator/actions/workflows/python-tests.yml)


Generate reviewable e-commerce copy from a semicolon-delimited CSV using Claude Message Batches. Product associations use a unique `id`, or `sku` when no ID is present. Two products can share the same name without sharing generated content.

## Walkthrough

Start with the [sample catalog](examples/input.csv) containing products with equal names and distinct SKUs; compare the [offline output fixture](examples/output-fixture.csv). Use the default dry-run for a safe review before considering billable execution.

**Design focus:** stable catalog identity, explicit cost boundaries, validation before writes, and recovery of uncertain batch outcomes. Read [the engineering notes on reliable automation](https://github.com/elidadutra187/elidadutra187/blob/main/engineering-notes.md).

**Verification evidence** (18 December 2026): [Python tests — passed in verified run](https://github.com/elidadutra187/seo-bulk-generator/actions/runs/46422905482). This links a completed historical check, not a promise of current or production test coverage. [Current workflow runs](https://github.com/elidadutra187/seo-bulk-generator/actions).

## Quick start

```bash
python -m venv .venv
# Activate the environment for your OS.
python -m pip install -r requirements.txt
python seo_generator.py --input examples/input.csv --output products-output.csv --dry-run
python seo_generator.py --help
python -m unittest discover -s tests -v
```

The default is a local plan: no API requests, output files or state files. `examples/input.csv` deliberately contains two fictitious products with the same name and different SKUs. `examples/output-fixture.csv` is a hand-written offline fixture, not an API result or a claim of model quality.

## Deliberate execution and costs

Configure `ANTHROPIC_API_KEY` privately in the environment or ignored `.env`. Optionally configure `ANTHROPIC_MODEL`; verify model availability in your account. Only the following explicit flag submits or resumes a billable batch:

```bash
python seo_generator.py --input examples/input.csv --output products-output.csv --execute
```

One request is created per unique product, with up to 2,048 output tokens per request plus input tokens. Actual cost depends on model prices, input and generated tokens, and failures/retries. No fixed budget or hard dollar cap is enforced by this CLI. Check [current batch pricing and processing behavior](https://platform.claude.com/docs/en/build-with-claude/batch-processing) before execution. Batches are asynchronous and can take up to 24 hours. The CLI waits up to one hour, polling every 60 seconds only during an explicit execution; run it again with the same input and state directory to resume.

Product names, categories and features are sent to Anthropic when executing. Use authorized data and review the provider's data policies. This audit and the automated tests do not call the paid API.

## Data contract and safeguards

- UTF-8/BOM CSV, `;` separator, `name` and at least one of `id`/`sku`. Empty rows are skipped; incomplete rows, missing names/identifiers, duplicate identifiers and duplicate headers are rejected before submission. Optional `category`/`features` default to empty strings. Identifiers stay strings, preserving leading zeros.
- Result IDs map to stable product identifiers, independent of names and result order. Legacy name-keyed cache files are rejected and must be regenerated.
- AI results must be objects with nonempty text fields and a list of string tags. HTML descriptions permit a small set of formatting tags without attributes. Invalid, duplicate, missing or unknown batch results stop application to the CSV. Fact checking, commercial accuracy, accessibility and SEO quality still require human review.
- Missing output columns are added. Titles and meta descriptions are capped at 65 and 155 characters. Source and existing output files are never overwritten; choose a new output path for another export. No store API publication is implemented.
- Resume data lives under ignored `.seo-state/<input-model-prompt-fingerprint>/state.json`. Changed input/model/prompt gets separate state. Keep state private: it contains catalog data and generated content. Do not commit or share it.
- A submission intent is saved exclusively before the network call. If submission outcome is unknown, reconcile the batch in the provider dashboard rather than deleting state and blindly resubmitting. This avoids automatic duplicate purchases; it is not a distributed exactly-once guarantee.

## Architecture

`CSV validation → stable identity map → explicit batch submission → bounded status polling → typed/HTML validation → new CSV export`. Resume state reuses completed results; no database, recurring job or service is required. Functions live in `seo_generator.py`; tests replace the API transport and use temporary files.

## Limitations and next steps

Live API behavior, quality and cost are not homologated by offline tests. CSV output is not a guarantee of search ranking, factual accuracy or commercial results. Large files are currently processed in memory. Review spreadsheet formula risks when opening untrusted catalogs in office tools. A provider-level spending cap and streaming CSV export are future work.

Security reporting: [SECURITY.md](SECURITY.md). License: [MIT](LICENSE). Author: Élida Dutra — e-commerce software, Growth and automation.
