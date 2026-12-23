"""How long deleted mail stays."""
import unittest

import fakes  # noqa: F401
from recover import rules

DAY, MB, NOW = 86400, 1_000_000, 1_800_000_000


def mail(days, mb=0.01):
    return {"saved": NOW - int(days * DAY), "size": int(mb * MB)}


class Rules(unittest.TestCase):
    def gone(self, mails, backup=NOW - 600, **kw):
        out = rules.to_remove(mails, rules.defaults(), NOW, backup, **kw)
        ids = [id(m) for m in mails]
        return [ids.index(id(m)) for m in out]

    def test_times(self):
        self.assertEqual(self.gone([mail(1), mail(29.9), mail(30.1), mail(6.9, 6), mail(7.1, 6)]), [2, 4])

    def test_most_per_user(self):
        # 40 + 40 + 40 MB in small mails is too much: the oldest go until it fits, but never in the first two days
        many = lambda days: [mail(days, 4) for _ in range(10)]
        self.assertEqual(self.gone(many(3) + many(5) + many(1)), list(range(10, 15)))
        self.assertEqual(self.gone(many(1) + many(1.5) + many(1.9)), [])

    def test_expired_mail_does_not_push_others_out(self):
        self.assertEqual(self.gone([mail(40, 4.9) for _ in range(30)] + [mail(20, 4.9)]), list(range(30)))

    def test_waits_for_the_backup(self):
        self.assertEqual(self.gone([mail(40)], backup=None), [])
        self.assertEqual(self.gone([mail(40)], backup=NOW - 7 * 3600), [])
        self.assertEqual(self.gone([mail(40)], backup=None, needs_backup=False), [0])

    def test_full_disk(self):
        self.assertEqual(self.gone([mail(1), mail(3)], backup=None, low_disk=True), [1])

    def test_what_people_see_is_what_happens(self):
        mails = [mail(d / 2, 3 if d % 3 else 8) for d in range(70)]
        s = rules.defaults()
        gone = rules.to_remove(mails, s, NOW, NOW - 60)
        self.assertTrue(all(due < NOW for m, due in zip(mails, rules.leaves(mails, s)) if m in gone))


if __name__ == "__main__":
    unittest.main()
