from __future__ import annotations

import json
import logging
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from shufflecut.domain.planning import create_edit_plan
from shufflecut.infrastructure.logging_setup import configure_logging
from shufflecut.infrastructure.manifest_store import MAX_MANIFESTS, ManifestStore
from shufflecut.infrastructure.paths import DATA_ROOT
from tests.helpers import context, source


class PersistenceTests(unittest.TestCase):
    def test_logging_writes_one_utf8_diagnostic_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            log_path = configure_logging(Path(temporary))
            logging.getLogger("tests.logging").error("Lỗi thử nghiệm Unicode")
            for handler in logging.getLogger().handlers:
                handler.flush()
            contents = log_path.read_text(encoding="utf-8")
            for handler in logging.getLogger().handlers:
                handler.close()
            logging.getLogger().handlers.clear()
        self.assertEqual(log_path.name, "shufflecut.log")
        self.assertIn("session_started", contents)
        self.assertIn("Lỗi thử nghiệm Unicode", contents)

    def test_manifest_contains_audit_data_without_native_reference(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        with tempfile.TemporaryDirectory() as temporary:
            path = ManifestStore(Path(temporary)).save(plan)
            manifest_text = path.read_text(encoding="utf-8")
            payload = json.loads(manifest_text)
        self.assertEqual(payload["plan_digest"], plan.plan_digest)
        self.assertEqual(len(payload["ordered_chunks"]), 2)
        self.assertNotIn("media_pool_item_ref", manifest_text)

    def test_only_the_newest_manifests_are_kept(self) -> None:
        base = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        with tempfile.TemporaryDirectory() as temporary:
            store = ManifestStore(Path(temporary))
            for index in range(MAX_MANIFESTS + 5):
                run = replace(base, context=replace(base.context, run_id="run-%02d" % index))
                saved = store.save(run)
                os.utime(saved, (index + 1, index + 1))
            names = sorted(path.stem for path in Path(temporary).glob("*.json"))
        self.assertEqual(len(names), MAX_MANIFESTS)
        self.assertEqual(names[-1], "run-%02d" % (MAX_MANIFESTS + 4))
        self.assertNotIn("run-00", names)

    def test_application_data_stays_inside_the_product_folder(self) -> None:
        self.assertEqual(DATA_ROOT, Path(__file__).resolve().parents[1] / "data")


if __name__ == "__main__":
    unittest.main()
