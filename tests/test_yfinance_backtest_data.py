import unittest
from datetime import date

import pandas as pd

from yfinance_backtest_data import _extract_ticker_frame, normalize_yfinance_frame


class YahooFinanceBacktestDataTests(unittest.TestCase):
    def test_extract_ticker_from_multiindex_download(self):
        columns = pd.MultiIndex.from_product(
            [["AAA.NS", "BBB.NS"], ["Open", "High", "Low", "Close", "Volume"]]
        )
        frame = pd.DataFrame(
            [[10, 12, 9, 11, 100, 20, 22, 19, 21, 200]],
            index=pd.DatetimeIndex(["2026-11-20 09:15"], tz="Asia/Kolkata"),
            columns=columns,
        )
        extracted = _extract_ticker_frame(frame, "AAA.NS", 2)
        self.assertEqual(list(extracted.columns), ["Open", "High", "Low", "Close", "Volume"])
        self.assertEqual(float(extracted.iloc[0]["Close"]), 11.0)

    def test_normalize_keeps_only_selected_nse_session(self):
        index = pd.DatetimeIndex(
            [
                "2026-11-20 09:00",
                "2026-11-20 09:15",
                "2026-11-20 15:30",
                "2026-11-21 09:15",
            ],
            tz="Asia/Kolkata",
        )
        frame = pd.DataFrame(
            {
                "Open": [10, 11, 12, 13],
                "High": [11, 12, 13, 14],
                "Low": [9, 10, 11, 12],
                "Close": [10.5, 11.5, 12.5, 13.5],
                "Volume": [10, 20, 30, 40],
            },
            index=index,
        )
        rows = normalize_yfinance_frame(frame, date(2026, 11, 20))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["timestamp"].strftime("%H:%M"), "09:15")
        self.assertEqual(rows[0]["volume"], 20)


if __name__ == "__main__":
    unittest.main()
