"""Focused API contract checks for changed Python modules."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from harness.contracts import check_contracts


class ContractTests(unittest.TestCase):
    def test_body_change_preserves_public_signature_but_signature_change_is_incomplete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "api.py"
            source.write_text("def public(value: int) -> int:\n    return value\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "api.py"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            base = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                                  text=True, stdout=subprocess.PIPE).stdout.strip()
            source.write_text("def public(value: int) -> int:\n    return value + 1\n", encoding="utf-8")
            impact = {"contract_candidates": ["api.py"]}
            self.assertEqual(check_contracts(impact, root, base)["status"], "PASSED")
            source.write_text("def public(value: str) -> int:\n    return len(value)\n", encoding="utf-8")
            result = check_contracts(impact, root, base)
            self.assertEqual(result["status"], "INCOMPLETE")
            self.assertEqual(result["public_api_changes"][0]["symbol"], "public")


if __name__ == "__main__":
    unittest.main()
