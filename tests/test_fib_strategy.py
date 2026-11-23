import unittest
from fib_strategy import calculate_fib_levels, detect_bullish_reversals, detect_bullish_sweep, detect_bullish_sweeps, backtest_bullish_reversals

def c(i, o, h, l, cl):
    return {"timestamp": i, "open": o, "high": h, "low": l, "close": cl, "volume": 1000}

class FibonacciReversalTests(unittest.TestCase):
    def setUp(self):
        self.levels = calculate_fib_levels(100, 120)
        self.base = [c(1,109,111,108.5,109.1),c(2,109.1,110.8,108.6,109),c(3,109,110.9,108.7,109.1),c(4,109.1,110.7,108.6,109),c(5,109,110.9,108.5,109.1)]

    def valid(self):
        return self.base + [c(6,109,109.6,107,108.8),c(7,109,112,108.9,111.6)]

    def test_fibonacci_levels(self):
        self.assertAlmostEqual(self.levels[0.5],110)
        self.assertAlmostEqual(self.levels[0.618],107.64)
        self.assertAlmostEqual(self.levels[0.786],104.28)

    def test_sweep_detection_compatibility(self):
        item={"timestamp":None,"open":108,"high":111,"low":107,"close":109}
        self.assertEqual(detect_bullish_sweep(item,self.levels)["fib_ratio"],0.618)
        deep={"timestamp":None,"open":105,"high":111,"low":103,"close":110.5}
        self.assertEqual([x["fib_ratio"] for x in detect_bullish_sweeps(deep,self.levels)],[0.5,0.618,0.786])

    def test_sweep_alone_is_not_buy(self):
        self.assertEqual(detect_bullish_reversals(self.base+[c(6,109,109.6,107,108.8)],self.levels),[])

    def test_full_sweep_reclaim_mss_displacement_confirms(self):
        result=detect_bullish_reversals(self.valid(),self.levels)
        self.assertEqual(len(result),1)
        signal=result[0]
        self.assertEqual(signal["fib_ratio"],0.618)
        self.assertEqual(signal["sweep_time"],6)
        self.assertEqual(signal["candle_time"],7)
        self.assertTrue(signal["reclaim_confirmed"] and signal["mss_confirmed"] and signal["displacement_confirmed"])
        self.assertEqual(signal["swept_swing_low"],108.5)
        self.assertEqual(signal["structure_break_level"],111)

    def test_no_reclaim_no_buy(self):
        rows=self.base+[c(6,109,109.6,107,108),c(7,109,112,108.9,111.6)]
        self.assertEqual(detect_bullish_reversals(rows,self.levels),[])

    def test_new_low_invalidates(self):
        rows=self.base+[c(6,109,109.6,107,108.8),c(7,108.8,109,106.8,108),c(8,109,112,108.9,111.6)]
        result=detect_bullish_reversals(rows,self.levels)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["sweep_time"],7)
        self.assertEqual(result[0]["candle_time"],8)

    def test_stop_touch_on_confirmation_candle_invalidates(self):
        rows=self.base+[c(6,109,109.6,107,108.8),c(7,109,112,107,111.6)]
        self.assertEqual(detect_bullish_reversals(rows,self.levels),[])

    def test_mss_without_displacement_no_buy(self):
        rows=self.base+[c(6,109,109.6,107,108.8),c(7,111.1,111.4,110.9,111.2)]
        self.assertEqual(detect_bullish_reversals(rows,self.levels),[])

    def test_backtest_uses_live_confirmation_and_stops_at_first_exit(self):
        rows = self.valid() + [c(8,111.6,113,111,112.5), c(9,112.5,114,112,113.5)]
        result = backtest_bullish_reversals(rows, self.levels, 1.0)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["candle_time"], 7)
        self.assertEqual(result[0]["entry_price"], 111.6)
        self.assertEqual(result[0]["outcome"], "Target hit")
        self.assertTrue(result[0]["target_hit"])
        self.assertFalse(result[0]["stop_hit"])

    def test_backtest_conservatively_counts_same_candle_stop_and_target(self):
        rows = self.valid() + [c(8,111.6,114,107,112.5)]
        result = backtest_bullish_reversals(rows, self.levels, 1.0)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["outcome"], "Stop first (same-candle ambiguity)")
        self.assertTrue(result[0]["stop_hit"])
        self.assertFalse(result[0]["target_hit"])

    def test_expired_confirmation_no_buy(self):
        rows=self.base+[c(6,109,109.6,107,108.8)]
        rows += [c(i,108.8,109.2,108.4,109) for i in range(7,11)]
        rows.append(c(11,109,112,108.9,111.6))
        self.assertEqual(detect_bullish_reversals(rows,self.levels),[])


    def test_four_candle_sequence_confirms_only_after_follow_through(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        def timed(offset, o, h, l, close):
            return {
                "timestamp": start + timedelta(minutes=15 * offset),
                "open": o, "high": h, "low": l, "close": close, "volume": 1000,
            }

        rows = [
            timed(0, 111, 112, 110.5, 111.5),
            timed(1, 111.5, 111.8, 107, 109),
            timed(2, 109, 114, 108, 113),
            timed(3, 113, 116, 112.5, 115),
        ]
        signals = detect_fib_reversal_sequences(rows, self.levels)
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal["sweep_time"], rows[1]["timestamp"])
        self.assertEqual(signal["breakout_time"], rows[2]["timestamp"])
        self.assertEqual(signal["candle_time"], rows[3]["timestamp"])
        self.assertEqual(signal["invalidation_price"], 107)
        self.assertEqual(signal["fib_ratio"], 0.618)

    def test_deepest_swept_level_is_reported_when_multiple_levels_reclaimed(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        rows = [
            c(start, 111, 112, 110.5, 111.5),
            c(start + timedelta(minutes=15), 111.5, 111.8, 106.5, 110.5),
            c(start + timedelta(minutes=30), 109, 114, 108, 113),
            c(start + timedelta(minutes=45), 113, 116, 112.5, 115),
        ]
        signals = detect_fib_reversal_sequences(rows, self.levels)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["fib_ratio"], 0.786)
        self.assertEqual(
            [item["ratio"] for item in signals[0]["swept_levels"]],
            [0.5, 0.618, 0.786],
        )

    def test_first_pattern_candle_sweep_blocks_sequence(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        rows = [
            c(start, 111, 112, 109, 111.5),
            c(start + timedelta(minutes=15), 111.5, 111.8, 107, 109),
            c(start + timedelta(minutes=30), 109, 114, 108, 113),
            c(start + timedelta(minutes=45), 113, 116, 112.5, 115),
        ]
        self.assertEqual(detect_fib_reversal_sequences(rows, self.levels), [])

    def test_third_candle_must_close_above_first_high(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        rows = [
            c(start, 111, 112, 110.5, 111.5),
            c(start + timedelta(minutes=15), 111.5, 111.8, 107, 109),
            c(start + timedelta(minutes=30), 109, 113, 108, 111.9),
            c(start + timedelta(minutes=45), 112, 116, 111.5, 115),
        ]
        self.assertEqual(detect_fib_reversal_sequences(rows, self.levels), [])

    def test_fourth_candle_must_be_bullish_and_close_above_breakout(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        rows = [
            c(start, 111, 112, 110.5, 111.5),
            c(start + timedelta(minutes=15), 111.5, 111.8, 107, 109),
            c(start + timedelta(minutes=30), 109, 114, 108, 113),
            c(start + timedelta(minutes=45), 114, 114.5, 112, 112.5),
        ]
        self.assertEqual(detect_fib_reversal_sequences(rows, self.levels), [])

    def test_new_low_after_sweep_invalidates_sequence(self):
        from datetime import datetime, timedelta
        from fib_strategy import detect_fib_reversal_sequences

        start = datetime(2026, 11, 20, 9, 15)
        rows = [
            c(start, 111, 112, 110.5, 111.5),
            c(start + timedelta(minutes=15), 111.5, 111.8, 107, 109),
            c(start + timedelta(minutes=30), 109, 114, 106.9, 113),
            c(start + timedelta(minutes=45), 113, 116, 112.5, 115),
        ]
        self.assertEqual(detect_fib_reversal_sequences(rows, self.levels), [])


if __name__ == "__main__":
    unittest.main()
