"""Synthetic data only: checks that each method recovers an effect that was built in, or finds none."""

import unittest

try:
    import numpy as np
    import pandas as pd
    from src import analysis as A
except ImportError:
    raise unittest.SkipTest('install requirements-analysis.txt to run these')


def frame(cells):
    """cells: (company, issue, date, response, count)"""
    rows = [
        dict(
            company=c,
            issue=i,
            received_date=d,
            response=r,
            sub_issue='',
            timely='Yes',
            state='',
            sub_product='Card',
            submitted_via='Web',
            group=c,
        )
        for c, i, d, r, n in cells
        for _ in range(n)
    ]
    df = pd.DataFrame(rows)
    df['year'] = df.received_date.str[:4].astype(int)
    return df


class AnalysisTest(unittest.TestCase):
    def test_share_change_and_kitagawa(self):
        np.testing.assert_allclose(A.share_change(np.array([[50, 60], [50, 40]])), [0.1, -0.1])
        n, k = np.array([[100, 100], [100, 100]]), np.array([[10, 20], [30, 40]])
        np.testing.assert_allclose(A.kitagawa(n, k), (0.1, 0), atol=1e-12)  # rates move, sizes do not
        n, k = np.array([[100, 300], [100, 100]]), np.array([[50, 150], [10, 10]])
        np.testing.assert_allclose(A.kitagawa(n, k), (0, 0.1), atol=1e-12)  # sizes move, rates do not
        n, k = np.array([[100, 0], [100, 120], [0, 80]]), np.array([[50, 0], [10, 30], [0, 40]])
        self.assertAlmostEqual(sum(A.kitagawa(n, k)), 70 / 200 - 60 / 200)  # exact with entry and exit

    def test_one_company_driving_a_change_is_not_supported(self):
        cells = [
            (f'C{i:02d}', issue, day, 'Closed with explanation', n)
            for i in range(1, 7)
            for day in ('2024-05-01', '2025-05-01')
            for issue, n in ((A.PURCHASE, 60 if (i, day[:4]) == (1, '2025') else 20), ('Other', 80))
        ]
        out, summary = A.h2(frame(cells))
        self.assertGreater(summary['change'], 0.01)
        self.assertAlmostEqual(out.set_index('excluded').change['C01'], 0)
        self.assertFalse(summary['supported'])

    def test_adjustment_removes_company_confounding(self):
        # Both issues have the same relief rate inside each company, but issue A is concentrated in the generous one
        cells = []
        for day in ('2024-05-01', '2025-05-01'):
            for company, rate, a, b in (('C01', 0.5, 400, 100), ('C02', 0.1, 100, 400)):
                for issue, n in (('A', a), ('B', b)):
                    cells += [
                        (company, issue, day, 'Closed with monetary relief', int(n * rate)),
                        (company, issue, day, 'Closed with explanation', n - int(n * rate)),
                    ]
        out, _, summary = A.h3(frame(cells))
        raw = out.set_index('issue')
        self.assertGreater(raw.rate['A'] - raw.rate['B'], 0.2)
        self.assertLess(summary['adjusted_spread'], 1e-6)

    def test_weekly_keeps_empty_weeks_and_drops_partial_ones(self):
        t = A.weekly(
            frame([('C01', 'A', d, 'x', 1) for d in ('2024-01-03', '2024-01-08', '2024-01-28', '2024-01-30')])
        )
        self.assertEqual([str(d.date()) for d in t.index], ['2024-01-08', '2024-01-15', '2024-01-22'])
        self.assertEqual(list(t['A']), [1, 0, 1])

    def test_nb_dispersion_recovery(self):
        rng = np.random.default_rng(1)
        mu = np.full(4000, 100.0)
        self.assertAlmostEqual(A.nb_alpha(rng.negative_binomial(20, 20 / 120, 4000), mu), 0.05, delta=0.005)
        self.assertLess(A.nb_alpha(rng.poisson(100, 4000), mu), 0.001)

    def test_alert_uses_past_weeks_only(self):
        days = pd.date_range('2024-01-01', '2025-12-28', freq='7D')
        rng = np.random.default_rng(2)
        counts = rng.poisson(60, len(days))
        counts[80] = 300
        df = frame(
            [('C01', 'A', str(d.date()), 'x', int(n)) for d, n in zip(days, counts)]
            + [('C01', 'A', '2025-12-28', 'x', 1)]
        )
        series, alerts = A.h4(df)[4], A.h4(df)[3]
        self.assertIn(str(days[80].date()), set(alerts.week))
        s = series.set_index('week').expected
        self.assertAlmostEqual(s[days[80]], counts[72:80].mean())  # the spike is not in its own baseline
        self.assertAlmostEqual(s[days[81]], counts[73:81].mean())


if __name__ == '__main__':
    unittest.main()
