"""python3 tests/test_override.py: other add-ons' lines in docker-compose.override.yml survive ours coming and going."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mailcow", "override.py")
OTHER = {"php-fpm-mailcow": "      - /opt/other/auth.php:/other/auth.php:ro # other", "nginx-mailcow": "      - /opt/other/run:/run/other # other"}


class Override(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.file = pathlib.Path(d.name, "o.yml")

    def tool(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", TOOL, args[0], self.file, *args[1:]]).returncode

    def places(self):
        """[(container, line)] of the other add-on"""
        out, service = [], None
        for line in self.file.read_text().splitlines():
            if line.startswith("  ") and line[2] not in " #":
                service = line.split(":")[0].strip()
            elif "/opt/other/" in line:
                out.append((service, line))
        return sorted(out)

    def test_others_under_our_headings(self):
        self.assertEqual(self.tool("add", "/opt/x"), 3)
        text = self.file.read_text()
        for service, line in OTHER.items():        # another add-on puts its lines under the headings that we wrote
            head = next((l for l in text.splitlines() if l.strip().startswith(service)), None)
            if head is None:
                text += f"  {service}: # other\n    volumes: # other\n{line}\n"
            else:
                a, b = text.split(head + "\n")
                volumes, rest = b.split("\n", 1)
                text = f"{a}{head}\n{volumes}\n{line}\n{rest}"
        self.file.write_text(text)
        self.assertEqual(self.places(), sorted(OTHER.items()))
        self.assertEqual(self.tool("add", "/opt/x"), 0)
        self.assertEqual(self.file.read_text(), text)
        self.assertEqual(self.tool("add", "/opt/moved"), 3)
        self.assertEqual(self.places(), sorted(OTHER.items()))
        self.assertNotIn("/opt/x/", self.file.read_text())
        self.assertEqual(self.tool("remove"), 3)
        self.assertEqual(self.places(), sorted(OTHER.items()))
        self.assertNotIn("/opt/moved", self.file.read_text())

    def test_last_one_out(self):
        """The headings may be another add-on's that left before us. Docker refuses headings with nothing under them."""
        self.assertEqual(self.tool("add", "/opt/x"), 3)
        self.file.write_text(self.file.read_text().replace(": # ", ": # was-"))
        self.assertEqual(self.tool("remove"), 3)
        self.assertFalse(self.file.exists())

    def test_nothing_is_left(self):
        self.assertEqual(self.tool("add", "/opt/x"), 3)
        self.assertEqual(self.tool("remove"), 3)
        self.assertFalse(self.file.exists())
        self.file.write_text("services:\n  dovecot-mailcow:\n    init: true\n")
        self.assertEqual(self.tool("add", "/opt/x"), 3)
        self.assertEqual(self.tool("remove"), 3)
        self.assertEqual(self.file.read_text(), "services:\n  dovecot-mailcow:\n    init: true\n")


if __name__ == "__main__":
    unittest.main()
