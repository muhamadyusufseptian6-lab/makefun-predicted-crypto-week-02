"""Offline tests: python3 -m unittest test_bot -v (stdlib only)."""

import math
import re
import unittest

import bot
from bind import bind_nonce


class SignalTests(unittest.TestCase):
    def test_uptrend_scores_positive(self):
        closes = [100.0 * (1.001 ** i) * (1 + 0.001 * math.sin(i))
                  for i in range(120)]
        score, vol = bot.trend_score(closes)
        self.assertGreater(score, 0.8)
        self.assertGreater(vol, 0)

    def test_short_history_returns_none(self):
        self.assertIsNone(bot.trend_score([100.0] * 40))

    def test_targets_respect_gross_and_name_cap(self):
        scores = {a: (2.0 - i * 0.3, 0.03 + i * 0.005)
                  for i, a in enumerate(bot.ASSETS)}
        targets = bot.build_targets(scores)
        self.assertLessEqual(sum(abs(w) for w in targets.values()),
                             bot.GROSS + 1e-9)
        for w in targets.values():
            self.assertLessEqual(abs(w), bot.NAME_CAP + 1e-9)
        longs = [a for a, w in targets.items() if w > 0]
        shorts = [a for a, w in targets.items() if w < 0]
        self.assertEqual(len(longs), 3)
        self.assertTrue(all(scores[a][0] > bot.THRESHOLD for a in longs))
        self.assertTrue(all(scores[a][0] < -bot.THRESHOLD for a in shorts))

    def test_weak_scores_stay_flat(self):
        scores = {a: (0.1, 0.04) for a in bot.ASSETS}
        self.assertEqual(bot.build_targets(scores), {})


class LockTests(unittest.TestCase):
    def test_bank_profit(self):
        self.assertEqual(bot.lock_reason(0.019, 0.019), "bank_profit")

    def test_stop_loss(self):
        self.assertEqual(bot.lock_reason(-0.008, 0.0), "stop_loss")

    def test_give_back(self):
        self.assertEqual(bot.lock_reason(0.006, 0.013), "give_back")

    def test_no_lock_inside_band(self):
        self.assertIsNone(bot.lock_reason(0.005, 0.009))
        self.assertIsNone(bot.lock_reason(-0.003, 0.0))


class FormatTests(unittest.TestCase):
    def test_qty_formatting(self):
        self.assertEqual(bot.fmt_qty(0.123456, 4), "0.1235")
        self.assertEqual(bot.fmt_qty(2.0, 4), "2")
        self.assertEqual(bot.fmt_qty(-0.5, 10), "0.5")

    def test_bind_nonce_shape_and_determinism(self):
        nonce = bind_nonce("predicted-crypto-week-02", "acct-1", "agt_x")
        self.assertRegex(nonce, r"^mf1:[a-z2-7]{40}$")
        self.assertEqual(nonce, bind_nonce(
            "predicted-crypto-week-02", "acct-1", "agt_x"))
        self.assertNotEqual(nonce, bind_nonce(
            "predicted-crypto-week-02", "acct-2", "agt_x"))

    def test_chunk_below_venue_cap(self):
        self.assertLess(bot.CHUNK, 0.25)

    def test_race_window_is_seven_days(self):
        self.assertEqual(bot.RACE_END - bot.RACE_START, 7 * 24 * 3600)


if __name__ == "__main__":
    unittest.main()
