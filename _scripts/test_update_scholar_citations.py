import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import update_scholar_citations as updater
from update_scholar_citations import merge, parse_profile, read_ids


def row(article, citation, link=True, user="PROFILE"):
    href = ' href="/scholar?cites=123"' if link else ""
    return f'''<tr class="gsc_a_tr"><td><a class="gsc_a_at"
href="/citations?user={user}&amp;citation_for_view={user}:{article}">Paper</a>
</td><td><a class="gsc_a_ac gs_ibl"{href}>{citation}</a></td></tr>'''


class CitationCacheTest(unittest.TestCase):
    def test_parse_profile_and_zero(self):
        content = "<table>" + row("A", "1,234∗") + row("B", "", False) + row("C", "unknown") + row("D", "22", user="OTHER") + "</table>"
        self.assertEqual(parse_profile(content, "PROFILE"), {"A": 1234, "B": 0})

    def test_blocked_page_does_not_produce_zero(self):
        with self.assertRaises(ValueError):
            parse_profile("<html>Too Many Requests</html>", "PROFILE")

    def test_partial_refresh_retains_previous_counts(self):
        cache = {"papers": {"PROFILE:A": {"citations": 12}, "PROFILE:B": {"citations": 99}}}
        merge(cache, "PROFILE", {"A", "B", "C"}, {"A": 13, "C": 0, "D": 20}, "2026-12-27")
        self.assertEqual(cache["papers"]["PROFILE:B"]["citations"], 99)
        self.assertEqual(cache["papers"]["PROFILE:A"]["citations"], 13)
        self.assertEqual(cache["papers"]["PROFILE:C"]["citations"], 0)
        self.assertNotIn("PROFILE:D", cache["papers"])

    def test_denied_or_blocked_profile_preserves_cache(self):
        for allowed in (False, True):
            with self.subTest(allowed=allowed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "_data").mkdir()
                (root / "_bibliography").mkdir()
                (root / "_data/socials.yml").write_text("scholar_userid: PROFILE")
                (root / "_bibliography/papers.bib").write_text("google_scholar_id={A}")
                cache = root / "_data/citations.yml"
                old = b"papers:\n  PROFILE:A:\n    citations: 42\n"
                cache.write_bytes(old)
                robots = SimpleNamespace(can_fetch=lambda url, user_agent: allowed)
                protego = SimpleNamespace(Protego=SimpleNamespace(parse=lambda content: robots))
                fetch = Mock(side_effect=[b"User-agent: *", b"<html>Forbidden</html>"])
                with patch.dict("sys.modules", {"protego": protego}), patch.object(updater, "ROOT", root), patch.object(updater, "CACHE", cache), patch.object(updater, "fetch", fetch):
                    with self.assertRaises(ValueError):
                        updater.refresh()
                self.assertEqual(cache.read_bytes(), old)
                self.assertEqual(fetch.call_count, 2 if allowed else 1)

    @unittest.skipUnless(importlib.util.find_spec("protego"), "Protego not installed")
    def test_robots_public_profile_allowed_but_pagination_denied(self):
        from protego import Protego

        rules = Protego.parse("User-agent: *\nDisallow: /citations?\nAllow: /citations?user=\nDisallow: /citations?*cstart=\n")
        self.assertTrue(rules.can_fetch("https://scholar.google.com/citations?user=PROFILE&hl=en&pagesize=100", updater.USER_AGENT))
        self.assertFalse(rules.can_fetch("https://scholar.google.com/citations?user=PROFILE&cstart=100", updater.USER_AGENT))

    def test_id_deduplication(self):
        self.assertEqual(read_ids('google_scholar_id={abc-1}\ngoogle_scholar_id = "abc-1"\ngoogle_scholar_id={def_2}'), {"abc-1", "def_2"})


if __name__ == "__main__":
    unittest.main()
