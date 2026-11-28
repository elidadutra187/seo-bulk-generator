import csv
import tempfile
import unittest
from pathlib import Path

from seo_generator import apply_to_csv, build_prompt, extract_products, sanitize_id


class SeoGeneratorTests(unittest.TestCase):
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
            stats = apply_to_csv({"Demo shirt": {"description": "<p>Example</p>", "seo_title": "A"*80, "seo_description": "B"*180, "tags": ["demo", "shirt"]}}, str(src), str(dst))
            self.assertEqual(stats, {"descriptions": 1, "titles": 1, "meta": 1, "tags": 1})
            with dst.open(encoding="utf-8-sig", newline="") as f:
                result = next(csv.DictReader(f, delimiter=";"))
            self.assertEqual(len(result["seo_title"]), 65)
            self.assertEqual(len(result["seo_description"]), 155)
            self.assertEqual(result["tags"], "demo, shirt")


if __name__ == "__main__":
    unittest.main()
