"""Verify local credentials and launcher routing without sending requests."""

from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ml_brain import DualRoleEnvironment
from ml_brain.backends import jev_config
from ml_brain.backends.jev import JevBackend
from ml_brain.scripts import jev_smoke
from ml_brain.tests.helpers.jev import scripted_transport


class JevConfigTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("TYPESAFE_API_KEY", None)
        self.path = Path(self.enterContext(TemporaryDirectory())) / ".env"
        self.enterContext(patch.object(jev_config, "_ENV_FILE", self.path))

    def test_missing_only_blocks_live_backend(self):
        with self.assertRaises(ValueError) as error:
            JevBackend()
        self.assertEqual(str(error.exception),
                         "TYPESAFE_API_KEY is missing.\nConfigure the environment variable or local .env file.")
        with closing(JevBackend(transport=scripted_transport(["stop"]))) as backend:
            self.assertEqual(backend.identity().provider, "typesafe")

    def test_literal_assignment_is_local_and_process_wins_even_if_empty(self):
        self.path.write_text("# local\nOTHER=ignored\nTYPESAFE_API_KEY='fake=local#1'\n", encoding="utf-8-sig")
        self.assertEqual(jev_config.require_api_key(), "fake=local#1")
        self.assertNotIn("TYPESAFE_API_KEY", os.environ)
        os.environ["TYPESAFE_API_KEY"] = "fake-process"
        self.assertEqual(jev_config.require_api_key(), "fake-process")
        os.environ["TYPESAFE_API_KEY"] = ""
        with self.assertRaisesRegex(ValueError, "missing"):
            jev_config.require_api_key()

    def test_invalid_key_is_never_echoed(self):
        for value in ("fake value", "fake\r\nheader", "fake\t", "fakeé"):
            for transport in (None, scripted_transport(["stop"])):
                with self.subTest(), patch.dict(os.environ, TYPESAFE_API_KEY=value):
                    with self.assertRaisesRegex(ValueError, "format") as error:
                        JevBackend(transport=transport)
                    self.assertNotIn("fake", str(error.exception))
        self.path.write_bytes(b"TYPESAFE_API_KEY=fake\xff")
        with closing(JevBackend(transport=scripted_transport(["stop"]))):
            pass  # Injected transports never read the local file.
        with self.assertRaisesRegex(ValueError, "UTF-8") as error:
            JevBackend()
        self.assertNotIn("fake", str(error.exception))

    def test_default_is_offline_and_does_not_forward_secret(self):
        os.environ["TYPESAFE_API_KEY"] = "fake-process"
        with patch.object(jev_smoke, "_bridge", return_value="bridge"), patch.object(
            jev_smoke.subprocess, "run",
        ) as run, patch.object(jev_smoke, "require_api_key") as key:
            run.return_value.returncode = 0
            self.assertEqual(jev_smoke.main([]), 0)
            self.assertIn("unittest", run.call_args.args[0])
            self.assertNotIn("TYPESAFE_API_KEY", run.call_args.kwargs["env"])
            key.assert_not_called()

    def test_bridge_never_inherits_key(self):
        os.environ["TYPESAFE_API_KEY"] = "fake-process"
        with patch("ml_brain.connection.environment.subprocess.Popen") as launch:
            with DualRoleEnvironment("bridge", "scenario"):
                self.assertNotIn("TYPESAFE_API_KEY", launch.call_args.kwargs["env"])

    def test_live_episode_requires_key_before_build(self):
        with patch.object(jev_smoke, "_bridge") as build, redirect_stderr(StringIO()) as errors:
            with self.assertRaises(SystemExit) as result:
                jev_smoke.main(["Settlement"])
            self.assertEqual(result.exception.code, 2)
            self.assertIn("TYPESAFE_API_KEY is missing.", errors.getvalue())
            build.assert_not_called()

    def test_offline_cannot_opt_into_paid_role(self):
        with patch.object(jev_smoke, "require_api_key") as key, redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                jev_smoke.main(["offline", "--role", "nation"])
            key.assert_not_called()

    def test_unique_outputs_and_failed_decisions(self):
        self.path.write_text("TYPESAFE_API_KEY=fake-local", encoding="utf-8")
        report = dict(turns=4, decisions=4, requests=40, errors=0, timeouts=0)
        with patch.object(jev_smoke, "_bridge", return_value="bridge"), patch.object(
            jev_smoke.subprocess, "check_output", return_value="test",
        ), patch.object(jev_smoke, "brains", return_value=0) as run, patch.object(
            jev_smoke.episode_usage, "summarize", return_value=report,
        ), redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()):
            for args in (["live"], ["--role", "settlement"], ["--role", "nation"]):
                self.assertEqual(jev_smoke.main(args), 0)
                self.assertIn(str(jev_smoke.CONFIG), run.call_args.args[0])
                expected = jev_smoke.select_nation if "nation" in args else None
                self.assertIs(run.call_args.kwargs["configure_run"], expected)
            report["errors"] = 1
            self.assertEqual(jev_smoke.main(["Nation"]), 1)
            first, second = [call.args[0] for call in run.call_args_list[-2:]]
            self.assertNotEqual(first[first.index("--output") + 1], second[second.index("--output") + 1])
            self.assertNotIn("fake-local", output.getvalue() + str(run.call_args_list))
