import csv
import tempfile
import unittest
from pathlib import Path

from seo_generator import apply_to_csv, build_prompt, extract_products, sanitize_id, main, submit_batch
from unittest.mock import patch
from unittest.mock import MagicMock
import seo_generator


class SeoGeneratorTests(unittest.TestCase):
    def test_default_cli_plan_cannot_call_api(self):
        with tempfile.TemporaryDirectory() as root:
            src, dst, state = Path(root)/'in.csv', Path(root)/'out.csv', Path(root)/'state'
            src.write_text('sku;name\nA;Fixture\n', encoding='utf-8')
            with patch('seo_generator.anthropic.Anthropic') as api:
                self.assertEqual(main(['--input', str(src), '--output', str(dst), '--state-dir', str(state)]), 0)
                api.assert_not_called()
            self.assertFalse(dst.exists())
            self.assertFalse(state.exists())

    def test_submission_maps_same_names_to_stable_identifiers(self):
        client = MagicMock()
        client.messages.batches.create.return_value.id = 'batch-fixture'
        with patch('seo_generator.anthropic.Anthropic', return_value=client) as factory:
            batch, identities = submit_batch([
                {'sku':'A','name':'Same','category':'Demo','features':'Fixture'},
                {'sku':'B','name':'Same','category':'Demo','features':'Fixture'}])
        self.assertEqual(batch, 'batch-fixture')
        self.assertEqual(set(identities.values()), {'sku:A','sku:B'})
        self.assertEqual(len(identities), 2)
        factory.assert_called_once_with(api_key=seo_generator.API_KEY, max_retries=0)
        requests = client.messages.batches.create.call_args.kwargs['requests']
        self.assertEqual(len(requests), 2)
        for request in requests:
            self.assertRegex(request['custom_id'], r'^[A-Za-z0-9_-]{1,64}$')
            self.assertEqual(request['params']['messages'][0]['role'], 'user')

    def test_unknown_submission_never_automatically_resubmits(self):
        with tempfile.TemporaryDirectory() as root:
            src, dst, state = Path(root)/'in.csv', Path(root)/'out.csv', Path(root)/'state'
            src.write_text('sku;name\nA;Fixture\n', encoding='utf-8')
            args = ['--input',str(src),'--output',str(dst),'--state-dir',str(state),'--execute']
            with patch('seo_generator.API_KEY', 'offline-fixture'), patch('seo_generator.submit_batch', side_effect=ConnectionError('fixture')) as submit:
                self.assertEqual(main(args), 2)
                self.assertEqual(main(args), 2)
                submit.assert_called_once()
            self.assertFalse(dst.exists())

    def test_same_name_products_keep_sku_associations(self):
        with tempfile.TemporaryDirectory() as root:
            src, dst = Path(root) / 'in.csv', Path(root) / 'out.csv'
            src.write_text('sku;name\nA;Same name\nB;Same name\n', encoding='utf-8')
            payload = lambda text: {'description': '<p>' + text + '</p>', 'seo_title': text,
                                    'seo_description': text, 'tags': ['fixture']}
            apply_to_csv({'sku:A': payload('First'), 'sku:B': payload('Second')}, str(src), str(dst))
            with dst.open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f, delimiter=';'))
            self.assertEqual([x['description'] for x in rows], ['<p>First</p>', '<p>Second</p>'])

    def test_invalid_rows_are_rejected_before_submission(self):
        for body in ('name\nExample\n', 'sku;name\nA;\n', 'sku;name\nA;First\nA;Second\n'):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as root:
                src = Path(root) / 'in.csv'; src.write_text(body, encoding='utf-8')
                with self.assertRaises(ValueError): extract_products(str(src))

    def test_output_never_silently_overwrites(self):
        with tempfile.TemporaryDirectory() as root:
            src, dst = Path(root) / 'in.csv', Path(root) / 'out.csv'
            src.write_text('sku;name\nA;Fixture\n', encoding='utf-8')
            dst.write_text('existing output', encoding='utf-8')
            with self.assertRaises(FileExistsError): apply_to_csv({}, str(src), str(dst))
            self.assertEqual(dst.read_text(), 'existing output')

    def test_invalid_ai_content_is_not_written(self):
        for payload in ({'description':'<script>alert(1)</script>'}, {'description':'<p>Safe</p>', 'tags':'wrong'}):
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as root:
                src, dst = Path(root) / 'in.csv', Path(root) / 'out.csv'
                src.write_text('sku;name\nA;Fixture\n', encoding='utf-8')
                with self.assertRaises(ValueError): apply_to_csv({'sku:A':payload}, str(src), str(dst))
                self.assertFalse(dst.exists())

    def test_prompt_contains_product_context(self):
        prompt = build_prompt("Demo shirt", "Apparel", "Cotton")
        for value in ("Demo shirt", "Apparel", "Cotton"):
            self.assertIn(value, prompt)

    def test_custom_ids_are_safe_and_distinct(self):
        self.assertRegex(sanitize_id("Camiseta / verão!", 1), r"^[A-Za-z0-9_-]+$")
        self.assertNotEqual(sanitize_id("Same name", 1), sanitize_id("Same name", 2))

    def test_csv_pipeline_without_network(self):
        with tempfile.TemporaryDirectory() as root:
            src, dst = Path(root) / "in.csv", Path(root) / "out.csv"
            src.write_text("name;category;features;sku;description;seo_title;seo_description;tags\nDemo shirt;Apparel;Cotton;DEMO-1;;;;\n", encoding="utf-8")
            self.assertEqual(extract_products(str(src))[0]["sku"], "DEMO-1")
            stats = apply_to_csv({"sku:DEMO-1": {"description": "<p>Example</p>", "seo_title": "A"*80, "seo_description": "B"*180, "tags": ["demo", "shirt"]}}, str(src), str(dst))
            self.assertEqual(stats, {"descriptions": 1, "titles": 1, "meta": 1, "tags": 1})
            with dst.open(encoding="utf-8-sig", newline="") as f:
                result = next(csv.DictReader(f, delimiter=";"))
            self.assertEqual(len(result["seo_title"]), 65)
            self.assertEqual(len(result["seo_description"]), 155)
            self.assertEqual(result["tags"], "demo, shirt")


if __name__ == "__main__":
    unittest.main()
