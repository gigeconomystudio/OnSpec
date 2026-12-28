# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The submission relay's own tests (relay/test), run with Node."""
import os
import shutil
import subprocess
import unittest

from tests import REPO


@unittest.skipUnless(shutil.which("node"), "needs Node")
class RelayTests(unittest.TestCase):
    def test_relay(self):
        done = subprocess.run(["node", "--test", "relay/test/"], cwd=REPO, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])

    def test_the_engines_report_is_what_the_relay_accepts(self):
        import json
        from onspec.suggest import issue_body, parse_answer, relay_payload
        from tests.test_suggest import ANSWER, MATCH, PART
        found, _ = parse_answer(ANSWER, PART, MATCH)
        payload = relay_payload(found, "OnSpec 0.2.0 (abc1234)")
        script = ("import { validateSuggestion, suggestionBody } from './relay/src/validate.js';"
                  "const p = JSON.parse(process.argv[1]);"
                  "console.log(JSON.stringify({ problem: validateSuggestion(p), body: suggestionBody(p) }))")
        done = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(payload)], cwd=REPO,
                              capture_output=True, text=True, timeout=60)
        got = json.loads(done.stdout)
        self.assertIsNone(got["problem"])
        self.assertEqual(got["body"], issue_body(found, "OnSpec 0.2.0 (abc1234)"))   # gh and relay file the same issue
