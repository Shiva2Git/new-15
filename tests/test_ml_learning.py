import unittest

from ml_learning import add_outcome, backup_bytes, candle_features, predict, restore_bytes, train


class LocalModelTests(unittest.TestCase):
    def test_candle_feature_vector_has_fixed_width(self):
        candles = [{"open": 100, "high": 103, "low": 99, "close": 102, "volume": 5000}]
        self.assertEqual(len(candle_features(candles)), 80)

    def test_train_predict_and_backup_round_trip(self):
        state = {"schema_version": 1, "feature_version": 1, "model_version": 0,
                 "trained": False, "weights": None, "examples": [], "predictions": [],
                 "feedback": [], "metrics": {}, "updated_at": None}
        for index in range(60):
            state = add_outcome(state, "strategy_3",
                                {"entry": 100 + index, "eligibility_candle_gain_pct": 4.0},
                                1.0 if index % 2 else -1.0, symbol="TEST")
        state = train(state, epochs=5)
        prediction = predict(state, "strategy_3", {"entry": 110})
        self.assertTrue(prediction["available"])
        self.assertGreaterEqual(prediction["probability_positive"], 0)
        self.assertLessEqual(prediction["probability_positive"], 1)
        restored = restore_bytes(backup_bytes(state))
        self.assertEqual(restored["model_version"], 1)
        self.assertEqual(len(restored["examples"]), 60)

    def test_training_requires_two_classes_and_minimum_samples(self):
        state = {"examples": [{"features": [0.0] * 100, "label": 1, "outcome_r": 1.0}
                              for _ in range(49)]}
        with self.assertRaises(ValueError):
            train(state)


if __name__ == "__main__":
    unittest.main()
