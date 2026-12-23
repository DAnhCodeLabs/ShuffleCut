from __future__ import annotations

import unittest
from unittest.mock import patch

from shufflecut.integration.errors import ResolveUnavailableError
from shufflecut.integration.resolve_bootstrap import get_resolve


class ResolveBootstrapTests(unittest.TestCase):
    def test_injected_internal_resolve_bypasses_external_probe(self) -> None:
        marker = object()
        with patch(
            "shufflecut.integration.resolve_bootstrap._resolve_process_is_running",
            return_value=False,
        ):
            self.assertIs(get_resolve(marker), marker)

    def test_missing_external_process_fails_before_native_scriptapp(self) -> None:
        with patch(
            "shufflecut.integration.resolve_bootstrap._resolve_process_is_running",
            return_value=False,
        ), self.assertRaisesRegex(ResolveUnavailableError, "mở Resolve"):
            get_resolve()


if __name__ == "__main__":
    unittest.main()
