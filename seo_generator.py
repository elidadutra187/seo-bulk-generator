"""
SEO Bulk Generator — Generate SEO descriptions at scale using Claude API

This script processes a CSV of products and generates:
- Rich HTML product descriptions
- SEO-optimized titles (max 65 chars)
- Meta descriptions (max 155 chars)
- Relevant tags

Uses Anthropic Batch API for cost-effective bulk processing.
"""

import os
import csv
import json
import time
import re
import argparse
import hashlib
from pathlib import Path
from html.parser import HTMLParser
from typing import Dict, List, Optional
from dotenv import load_dotenv

load_dotenv()

try:
    import anthropic
except ImportError:
    print("Please install: pip install anthropic")
    exit(1)


# ═══════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════

API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
INPUT_CSV = os.getenv("INPUT_CSV", "products_input.csv")
OUTPUT_CSV = os.getenv("OUTPUT_CSV", "products_output.csv")
BATCH_FILE = "batch_results.json"

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")
MAX_TOKENS = 2048


# ═══════════════════════════════════════════════════════════════
# PROMPTS
# ═══════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """You are an expert e-commerce copywriter specializing in SEO-optimized product descriptions.

Your writing style:
- Engaging and persuasive, but not pushy
- Focus on benefits, not just features
- Natural keyword integration
- Scannable structure with short paragraphs

NEVER use:
- Generic phrases like "high quality", "best product", "amazing"
- Prices or discounts
- Competitor comparisons
- Unverifiable claims

Return ONLY valid JSON with this structure (no markdown, escape quotes):
{
  "description": "<html description with <p> tags, min 200 words>",
  "seo_title": "max 65 chars — Product Name | Brand",
  "seo_description": "max 155 chars — compelling summary",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5"]
}"""


def build_prompt(product_name: str, category: str, features: str) -> str:
    """Build the user prompt for a single product."""
    return f"""Product: {product_name}
Category: {category}
Features: {features}

Generate an SEO-optimized description for this product."""


# ═══════════════════════════════════════════════════════════════
# BATCH PROCESSING
# ═══════════════════════════════════════════════════════════════

def extract_products(input_file: str) -> List[Dict]:
    """Extract products from CSV file."""
    products = []

    with open(input_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter=';')
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise ValueError('CSV header names must be unique.')
        if 'name' not in headers or not any(key in headers for key in ('sku', 'id')):
            raise ValueError('CSV requires name and sku or id columns.')
        seen = set()
        for line, row in enumerate(reader, 2):
            if not any(value for value in row.values()):
                continue
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'Malformed CSV row {line}.')
            if not row.get('name', '').strip():
                raise ValueError(f'Missing product name at row {line}.')
            identity = product_identity(row)
            if identity in seen:
                raise ValueError(f'Duplicate product identifier at row {line}.')
            seen.add(identity)
            products.append({
                'name': row.get('name', ''),
                'category': row.get('category', ''),
                'features': row.get('features', ''),
                'sku': row.get('sku', ''),
                'id': row.get('id', ''),
            })

    return products


def product_identity(product: Dict) -> str:
    for field in ('id', 'sku'):
        value = str(product.get(field) or '').strip()
        if value:
            return field + ':' + value
    raise ValueError('Every product requires a stable id or SKU.')


class DescriptionValidator(HTMLParser):
    allowed = {'p', 'strong', 'em', 'ul', 'ol', 'li', 'h2', 'h3', 'br'}

    def handle_starttag(self, tag, attrs):
        if tag not in self.allowed or attrs:
            raise ValueError('Generated description contains unsupported HTML.')

    def handle_endtag(self, tag):
        if tag not in self.allowed:
            raise ValueError('Generated description contains unsupported HTML.')


def validate_result(data: Dict) -> Dict:
    if not isinstance(data, dict):
        raise ValueError('Generated result must be a JSON object.')
    for field in ('description', 'seo_title', 'seo_description'):
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise ValueError('Generated text fields must be nonempty strings.')
    tags = data.get('tags')
    if not isinstance(tags, list) or not all(isinstance(tag, str) and tag.strip() for tag in tags):
        raise ValueError('Generated tags must be a list of nonempty strings.')
    if len(tags) > 30 or any(len(tag) > 100 for tag in tags) or len(data['description']) > 100000:
        raise ValueError('Generated content exceeds size limits.')
    DescriptionValidator(convert_charrefs=True).feed(data['description'])
    return {key: data[key] for key in ('description', 'seo_title', 'seo_description', 'tags')}


def sanitize_id(name: str, idx: int) -> str:
    """Generate safe custom_id for Batch API."""
    safe = re.sub(r'[^a-zA-Z0-9_-]', '_', name)[:50]
    return f"{idx:04d}_{safe}"


def submit_batch(products: List[Dict]) -> tuple:
    """Submit batch request to Anthropic API."""
    # A timed-out create request can already have been accepted. Reconcile the
    # saved submission intent instead of letting SDK retries buy a second batch.
    client = anthropic.Anthropic(api_key=API_KEY, max_retries=0)

    requests = []
    id_map = {}

    for idx, product in enumerate(products):
        identity = product_identity(product)
        cid = sanitize_id(hashlib.sha256(identity.encode()).hexdigest(), idx)
        id_map[cid] = identity

        prompt = build_prompt(
            product['name'],
            product['category'],
            product['features']
        )

        requests.append({
            "custom_id": cid,
            "params": {
                "model": MODEL,
                "max_tokens": MAX_TOKENS,
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": prompt}],
            }
        })

    print(f"Submitting batch with {len(requests)} requests...")
    batch = client.messages.batches.create(requests=requests)
    print(f"Batch ID: {batch.id}")

    return batch.id, id_map


def wait_for_batch(batch_id: str, timeout: float = 3600, poll_seconds: float = 60) -> None:
    """Wait for batch processing to complete."""
    client = anthropic.Anthropic(api_key=API_KEY)

    print(f"Waiting for batch {batch_id}...")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        batch = client.messages.batches.retrieve(batch_id)
        counts = batch.request_counts
        done = counts.succeeded + counts.errored + counts.expired + counts.canceled
        total = done + counts.processing

        print(f"  Progress: {done}/{total} (succeeded: {counts.succeeded}, errors: {counts.errored})")

        if batch.processing_status == 'ended':
            print("Batch completed!")
            return

        time.sleep(poll_seconds)
    raise TimeoutError('Batch still processing; resume with the same state directory.')


def collect_results(batch_id: str, id_map: Dict) -> Dict:
    """Collect results from completed batch."""
    client = anthropic.Anthropic(api_key=API_KEY)

    results = {}
    errors = []

    for result in client.messages.batches.results(batch_id):
        cid = result.custom_id
        if cid not in id_map:
            errors.append({'id': cid, 'error': 'unknown_result_id'})
            continue
        identity = id_map[cid]

        if result.result.type == 'succeeded':
            try:
                text = ''.join(block.text for block in result.result.message.content if getattr(block, 'type', 'text') == 'text').strip()
                # Clean markdown code blocks if present
                text = re.sub(r'^```(?:json)?\s*', '', text)
                text = re.sub(r'\s*```$', '', text)
                data = validate_result(json.loads(text))
                if identity in results:
                    raise ValueError('Duplicate batch result.')
                results[identity] = data
            except (ValueError, AttributeError, TypeError):
                errors.append({'id': cid, 'error': 'invalid_generated_result'})
        else:
            errors.append({'id': cid, 'error': result.result.type})

    print(f"Results: {len(results)} OK, {len(errors)} errors")
    if errors or len(results) != len(id_map):
        raise ValueError('Batch has missing or invalid results; no output was applied. Review the batch in the provider dashboard.')
    return results


def apply_to_csv(results: Dict, input_file: str, output_file: str) -> Dict:
    """Apply generated content back to CSV."""
    stats = {'descriptions': 0, 'titles': 0, 'meta': 0, 'tags': 0}
    rows_out = []
    if Path(output_file).exists() or Path(input_file).resolve() == Path(output_file).resolve():
        raise FileExistsError('Choose a new output path; existing files are never overwritten.')
    products = extract_products(input_file)
    known = {product_identity(product) for product in products}
    # Reject legacy name-keyed caches rather than guessing associations.
    if not set(results).issubset(known):
        raise ValueError('Results contain unknown identifiers. Regenerate legacy name-keyed caches.')
    validated = {key: validate_result(value) for key, value in results.items()}

    with open(input_file, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter=';')
        headers = list(reader.fieldnames or [])
        for field in ('description', 'seo_title', 'seo_description', 'tags'):
            if field not in headers:
                headers.append(field)

        for row in reader:
            if not any(value for value in row.values()):
                continue
            identity = product_identity(row)
            if identity in validated:
                res = validated[identity]

                if res.get('description'):
                    row['description'] = res['description']
                    stats['descriptions'] += 1

                if res.get('seo_title'):
                    row['seo_title'] = res['seo_title'][:65]
                    stats['titles'] += 1

                if res.get('seo_description'):
                    row['seo_description'] = res['seo_description'][:155]
                    stats['meta'] += 1

                if res.get('tags'):
                    row['tags'] = ', '.join(res['tags'])
                    stats['tags'] += 1

            rows_out.append(row)

    with open(output_file, 'x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=headers, delimiter=';')
        writer.writeheader()
        writer.writerows(rows_out)

    print(f"\nResults saved to: {output_file}")
    print(f"  Descriptions: {stats['descriptions']}")
    print(f"  SEO Titles: {stats['titles']}")
    print(f"  Meta Descriptions: {stats['meta']}")
    print(f"  Tags: {stats['tags']}")

    return stats


# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════

def input_fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    digest.update((MODEL + SYSTEM_PROMPT + str(MAX_TOKENS) + 'identity-schema-v2').encode())
    return digest.hexdigest()


def main(argv=None):
    """Validate locally by default; only --execute can submit a paid batch."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', default=INPUT_CSV, help='Semicolon-delimited UTF-8 CSV')
    parser.add_argument('--output', default=OUTPUT_CSV, help='New output path; never overwritten')
    parser.add_argument('--state-dir', default='.seo-state', help='Private resumable state directory')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--dry-run', action='store_true', help='Validate and plan without API calls (default)')
    action.add_argument('--execute', action='store_true', help='Submit or resume a billable batch')
    args = parser.parse_args(argv)
    try:
        products = extract_products(args.input)
        if not products or len(products) > 100000:
            raise ValueError('Supply between 1 and 100000 unique products.')
        if Path(args.output).exists() or Path(args.input).resolve() == Path(args.output).resolve():
            raise FileExistsError('Choose a new output path.')
        fingerprint = input_fingerprint(args.input)
        print(f'Validated products: {len(products)}; model: {MODEL}; maximum output tokens per product: {MAX_TOKENS}')
        if not args.execute:
            print('Dry run: no API requests and no output files written. Use --execute only after reviewing API costs.')
            return 0
        if not API_KEY:
            raise ValueError('ANTHROPIC_API_KEY is required for --execute.')
        directory = Path(args.state_dir) / fingerprint
        directory.mkdir(parents=True, exist_ok=True)
        state_path = directory / 'state.json'
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding='utf-8'))
            if state.get('fingerprint') != fingerprint or state.get('schema') != 2:
                raise ValueError('State does not match this input/model/schema.')
            if not state.get('batch_id'):
                raise ValueError('Submission outcome is unknown. Reconcile in the provider dashboard before resubmitting.')
        else:
            # Exclusive creation prevents concurrent CLI runs from submitting twice.
            state = {'schema': 2, 'fingerprint': fingerprint, 'status': 'submitting'}
            with state_path.open('x', encoding='utf-8') as handle:
                json.dump(state, handle)
            batch_id, id_map = submit_batch(products)
            state.update(batch_id=batch_id, id_map=id_map, status='processing')
            save_state(state_path, state)
        if 'results' not in state:
            wait_for_batch(state['batch_id'])
            state['results'] = collect_results(state['batch_id'], state['id_map'])
            state['status'] = 'completed'
            save_state(state_path, state)
        current = input_fingerprint(args.input)
        if current != fingerprint:
            raise ValueError('Input changed while the batch was processing.')
        apply_to_csv(state['results'], args.input, args.output)
        return 0
    except (ValueError, OSError, TimeoutError):
        print('Operation stopped. Check CSV identifiers, new output path, private state and batch status. No automatic resubmission was attempted.')
        return 2
    except Exception:
        print('Provider operation failed. Keep the private state and reconcile batch status before retrying. Credentials and response bodies are not logged.')
        return 3


def save_state(path, state):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


if __name__ == '__main__':
    raise SystemExit(main())
