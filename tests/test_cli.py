"""Safe CLI and redirected-I/O smoke checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

LAUNCHER = Path(__file__).resolve().parents[1] / "agent_desktop.py"


def call(*args, input_text=""):
    return subprocess.run(
        [sys.executable, "-B", str(LAUNCHER), *map(str, args)],
        input=input_text, capture_output=True, text=True, encoding="utf-8",
        timeout=15,
    )


class CliTests(unittest.TestCase):
    def test_version(self):
        result = call("--version")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "0.1.0rc2")

    def test_help(self):
        result = call("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--log", result.stdout)

    def test_missing_command(self):
        self.assertEqual(call().returncode, 2)

    def test_no_option_abbreviation(self):
        for option in ("--nat","--tim=1","--lo=unused"):
            with self.subTest(option=option):
                result = call(option)
                self.assertEqual(result.returncode, 2)
                self.assertIn("unrecognized arguments: " + option, result.stderr)

    def test_invalid_timeouts(self):
        for value in ("0", "-1", "nan", "inf", "-inf", "abc"):
            with self.subTest(value=value):
                self.assertEqual(
                    call("--timeout=" + value, "--", sys.executable).returncode,
                    2,
                )


@unittest.skipUnless(os.name == "nt", "Windows CLI smoke")
class WindowsSmokeTests(unittest.TestCase):
    def test_redirected_stdout(self):
        result = call("--", sys.executable, "-c", "print('hello')")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "hello")

    def test_redirected_argument_roundtrip(self):
        args = ["", "with spaces", 'double"quote', "backslash\\", "Unicode \u00e4\u6f22"]
        result = call(
            "--", sys.executable, "-c",
            "import json,sys; print(json.dumps(sys.argv[1:]))", *args,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), args)

    def test_exclusive_log(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "combined output.log"
            args = (
                "--log", log, "--", sys.executable, "-c",
                "import sys; assert sys.stdin.read()==''; "
                "print('output'); print('error', file=sys.stderr)",
            )
            result = call(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            before = log.read_bytes()
            self.assertIn(b"output", before)
            self.assertIn(b"error", before)
            self.assertEqual(call(*args).returncode, 2)
            self.assertEqual(log.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
