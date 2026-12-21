"""The scheduled workflow's safety properties, read as text (no YAML parser in
the requirements), and the wait before the class alerts go out. No network."""
from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import wait_for_feed

ROOT = Path(__file__).resolve().parents[1]
UPDATE = (ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8")
STEPS = {m.group(1): m.group(0) for m in re.finditer(r"      - name: (.+)\n(?:(?!      - ).*\n?)*", UPDATE)}


class UpdateWorkflowTests(unittest.TestCase):
    def test_alerts_are_parked_before_the_commit_and_sent_after_it(self):
        self.assertEqual(list(STEPS), [
            "Settle the last run's class alerts", "Check for new classes", "Build the feeds into docs/", "Commit",
            "Wait for the new feed to be live", "Send the class alerts", "Check that UCB refreshed"])
        self.assertIn("watcher.py --ucb --all --park", STEPS["Check for new classes"])
        self.assertEqual(UPDATE.count("git commit"), 1)

    def test_commit_and_send_survive_a_failed_build(self):
        for name in ("Commit", "Send the class alerts"):
            self.assertRegex(STEPS[name], r"if: \$\{\{ !cancelled\(\)")
        self.assertIn("steps.checkout.outcome == 'success'", STEPS["Commit"])

    def test_nothing_is_sent_unless_the_state_was_committed(self):
        """The next run finds the classes of a lost state again, and may group
        them under another record name, which CloudKit would push again."""
        self.assertRegex(STEPS["Send the class alerts"],
                         r"if: \$\{\{ [^|\n]*&& steps\.commit\.outcome == 'success' [^|\n]*\}\}")

    def test_only_the_sending_steps_get_the_key(self):
        self.assertEqual([name for name, step in STEPS.items() if "secrets." in step],
                         ["Settle the last run's class alerts", "Send the class alerts"])

    def test_step_limits_fit_in_the_jobs(self):
        steps = sum(int(m) for m in re.findall(r"^        timeout-minutes: (\d+)", UPDATE, re.M))
        job = int(re.search(r"^    timeout-minutes: (\d+)", UPDATE, re.M).group(1))
        self.assertLess(steps, job)
        self.assertLessEqual(job, 60)

    def test_actions_and_packages_are_pinned(self):
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            for ref in re.findall(r"uses: \S+@(\S+)", text):
                self.assertRegex(ref, r"^[0-9a-f]{40}$", path.name)
            for line in re.findall(r"pip install .*", text):
                self.assertEqual(line, "pip install --require-hashes --only-binary=:all: -r requirements.lock")


class WaitForFeedTests(unittest.TestCase):
    def _main(self, stamps):
        with tempfile.TemporaryDirectory() as folder:
            feed = Path(folder) / "classes.json"
            feed.write_text(json.dumps({"generated_at": "new"}))
            clock, out = [0.0], io.StringIO()
            urls = []

            def urlopen(url, timeout=None):
                urls.append(url)
                stamp = stamps[min(len(urls), len(stamps)) - 1]
                if isinstance(stamp, Exception):
                    raise stamp
                return io.BytesIO(json.dumps({"generated_at": stamp}).encode())
            with patch.object(wait_for_feed.urllib.request, "urlopen", urlopen), \
                 patch.object(wait_for_feed.time, "monotonic", lambda: clock[0]), \
                 patch.object(wait_for_feed.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)), \
                 redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = wait_for_feed.main([str(feed), "https://x.test/classes.json"])
        return code, out.getvalue(), urls, clock[0]

    def test_returns_once_the_new_feed_is_served(self):
        code, out, urls, _ = self._main(["old", OSError("reset"), "new"])
        self.assertEqual((code, len(urls), len(set(urls))), (0, 3, 3), "each poll has its own address")
        self.assertNotIn("::warning::", out)

    def test_gives_up_with_a_warning_and_never_fails(self):
        code, out, _, waited = self._main(["old"])
        self.assertEqual(code, 0)
        self.assertIn("::warning::", out)
        self.assertLessEqual(waited, 300)


if __name__ == "__main__":
    unittest.main()
