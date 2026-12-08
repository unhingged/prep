import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1] / "skills" / "prep"  # the skill, as installed
sys.path.insert(0, str(ROOT / "scripts"))

import prep  # noqa: E402
from preplib import store  # noqa: E402

EMAIL = """Hi Anna,

Thanks for the call yesterday. It was great to hear about the new office.

Our Basic plan is €12 per month. The Pro plan is €29 per month. Annual billing saves 20%.

Could you confirm by Friday which plan you prefer? Dr. Kovács will set up the account.

Best,
Zoltán
+36 30 123 4567
"""

EMAIL_PLAN = [
    {"title": "Greeting", "brief": "Opens the email.", "starts_with": "Hi Anna,"},
    {"title": "Thanks", "brief": "Thanks for the call.", "starts_with": "Thanks for the call"},
    {"title": "Pricing", "brief": "Two plans and the annual discount.", "starts_with": "Our Basic plan is €12"},
    {"title": "Request", "brief": "Asks for a decision by Friday.", "starts_with": "Could you confirm"},
    {"title": "Signature", "brief": "Name and phone.", "starts_with": "Best, Zoltán"},
]


class PrepTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="prep-test-"))
        self.env = mock.patch.dict(os.environ, {"PREP_HOME": str(self.tmp / "home"), "PREP_NO_BROWSER": "1"})
        self.env.start()
        os.environ.pop("PREP_BROWSER", None)
        store.ensure_home()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *argv, stdin=None):
        """Run prep.py in-process; returns (exit code, parsed JSON or raw text)."""
        buf, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin) if stdin is not None else sys.stdin), \
                redirect_stdout(buf), redirect_stderr(err):
            code = prep.main(list(argv))
        raw = buf.getvalue()
        try:
            return code, json.loads(raw)
        except json.JSONDecodeError:
            return code, raw

    def new_email_session(self, plan=EMAIL_PLAN):
        code, res = self.cli("new", "--segments", "--title", "Offer email", stdin=EMAIL)
        self.assertEqual(code, 0, res)
        sid = res["session"]
        code, res = self.cli("segment", "--session", sid, stdin=json.dumps(plan))
        self.assertEqual(code, 0, res)
        return sid
