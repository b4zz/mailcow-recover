"""The scripts in backup/: what can be tested without a mail server."""
import json
import os
import pathlib
import re
import runpy
import subprocess
import tempfile
import unittest

BACKUP = pathlib.Path(__file__).resolve().parent.parent / "backup"


class Backup(unittest.TestCase):
    def test_shell_scripts_parse(self):
        for f in ("mailcow-backup", "install.sh"):
            subprocess.run(["bash", "-n", str(BACKUP / f)], check=True)

    def test_scripts_can_be_run(self):
        for f in ("mailcow-backup", "install.sh", "mail-restore", "second-copy", "copy-status-receive"):
            self.assertTrue(os.access(BACKUP / f, os.X_OK), f)

    def test_example_jobs_name_units_that_exist(self):
        for job in json.loads((BACKUP.parent / "jobs.example.json").read_text()):
            for unit in (job.get("unit"), job.get("timer")):
                self.assertTrue(unit is None or (BACKUP / "systemd" / unit).is_file(), unit)

    def test_guide_names_only_commands_that_exist(self):
        script = (BACKUP / "mailcow-backup").read_text()
        for word in set(re.findall(r"`?mailcow-backup (run|maintain|verify|status|init|restic)\b", (BACKUP.parent / "docs/backup.md").read_text())):
            self.assertRegex(script, rf"(?m)^  (\w+ ?\| ?)*{word}\b")

    def copy(self, settings, **state):
        d = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / "env").write_text("export RESTIC_REPOSITORY='s3:first'\nAWS_ACCESS_KEY_ID=a\n")
        (d / "password").write_text("x")
        (d / "settings").write_text(settings.replace("DIR", str(d)))
        return runpy.run_path(str(BACKUP / "second-copy"))["Copy"](d)

    def test_copy_stops_without_its_disk(self):
        c = self.copy("COPY_TO=DIR/disk/copy\nNEEDS_MOUNT=DIR/disk\n")
        with self.assertRaisesRegex(RuntimeError, "not connected"):
            c.ready()
        self.assertFalse(c.repo.exists())

    def test_copy_stops_on_a_full_disk(self):
        with self.assertRaisesRegex(RuntimeError, "nearly full"):
            self.copy("COPY_TO=DIR/copy\nMIN_FREE_GB=99999999\n").ready()

    def test_copy_writes_to_the_second_place_only(self):
        c = self.copy("COPY_TO=DIR/copy\n")
        self.assertEqual(c.local["RESTIC_REPOSITORY"], str(c.repo))
        self.assertEqual(c.both["RESTIC_REPOSITORY"], str(c.repo))
        self.assertEqual(c.both["RESTIC_FROM_REPOSITORY"], "s3:first")

    def test_receiver_takes_only_a_report(self):
        for bad in ("", "nonsense", "[]"):
            self.assertNotEqual(subprocess.run(["python3", "-I", str(BACKUP / "copy-status-receive")], input=bad, text=True, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
