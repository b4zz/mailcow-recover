"""Every text on the pages has a Danish and a German version."""
import pathlib
import re
import unittest

STATIC = pathlib.Path(__file__).parent.parent / "web" / "static"


class Languages(unittest.TestCase):
    def test_all_translated(self):
        words = (STATIC / "lang.js").read_text()
        have = set(re.findall(r'^  "((?:[^"\\]|\\.)*)": \{da:', words, re.M))
        code = (STATIC / "app.js").read_text() + (STATIC / "signin.js").read_text() + words.split("const WORDS")[0]
        used = set(re.findall(r'\btr\("((?:[^"\\]|\\.)*)"', code))
        used |= set(re.findall(r'"((?:[^"\\]|\\.)*)"', " ".join(re.findall(r"const ERRORS = \{.*?\n\};|const T = \{.*?\};|const J = \{.*?\};|const P = \[.*?\]\];|const PAGES = .*?;|const groupName = .*?;|const COLUMNS = .*?;|n\(\"\w+\", \"[^\"]+\"", code, re.S))))
        skip = re.compile(r"^(ask|choose|off|backups|mailboxes|activity|settings|\w+_\w+|)$")
        self.assertEqual(sorted(x for x in used - have if not skip.match(x)), [])


if __name__ == "__main__":
    unittest.main()
