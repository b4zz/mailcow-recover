"""One person cannot take all the places, or stand in line for the backups more than once."""
import threading

from recover.orders import AT_ONCE
from test_access import ADMIN, BO, USER, Case


class Fair(Case):
    def hold(self, count, who, most):
        """Enters `count` and stays there until the test is over."""
        gate = self.o._only(count, who, most)
        gate.__enter__()
        self.addCleanup(gate.__exit__, None, None, None)

    def test_places(self):
        anna = {"role": "user", "user": "anna@one.example"}
        for _ in range(AT_ONCE):
            self.hold(self.o.here, anna, AT_ONCE)
        self.refused("slow", "me", USER)
        self.assertEqual(self.do("me", BO)["user"], "bo@one.example")
        self.do("me", ADMIN)

    def test_place_is_given_back(self):
        for _ in range(AT_ONCE + 2):
            self.do("me")
            self.refused("invalid", "older", q=["a"])       # also after a refusal
        self.assertFalse(self.o.here)

    def test_one_look_into_the_backups(self):
        anna = {"role": "user", "user": "anna@one.example"}
        self.hold(self.o.looking, anna, 1)
        with self.assertRaises(Exception) as e, self.o._only(self.o.looking, anna, 1):
            pass
        self.assertEqual(getattr(e.exception, "code", ""), "slow")
        with self.o._only(self.o.looking, {"role": "user", "user": "bo@one.example"}, 1):
            pass

    def test_many_at_the_same_time(self):
        seen, errors = [], []
        anna = {"role": "user", "user": "anna@one.example"}
        start = threading.Barrier(20)

        def go():
            start.wait()
            try:
                with self.o._only(self.o.here, anna, AT_ONCE):
                    seen.append(self.o.here[("user", "anna@one.example")])
            except Exception as e:
                errors.append(e.code)
        threads = [threading.Thread(target=go) for _ in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertLessEqual(max(seen), AT_ONCE)
        self.assertEqual(len(seen) + len(errors), 20)
        self.assertFalse(self.o.here)
