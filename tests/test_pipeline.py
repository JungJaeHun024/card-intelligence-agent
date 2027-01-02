import csv, tempfile, unittest
from pathlib import Path
from src.pipeline import FIELDS, ingest, summarize


class PipelineTest(unittest.TestCase):
    def test_import_replay_and_aggregation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / 'fixture.csv'
            db = root / 'fixture.db'

            def row(i, d='2025-01-01', product='Credit card', timely='Yes', issue='Synthetic billing'):
                return [i, d, product, issue, '', 'Synthetic company', '', timely, '']

            with f.open('w', newline='') as stream:
                w = csv.writer(stream)
                w.writerow(FIELDS)
                w.writerows(
                    [
                        row('1'),
                        row('2', timely='No'),
                        row('3', timely=''),
                        row('4', product='Prepaid card'),
                        row('5', d='invalid'),
                        row('6', d='2023-01-01'),
                        row('1'),
                    ]
                )
            result = ingest(db, f, source_kind='synthetic_test')
            self.assertEqual(
                result,
                dict(rows_read=7, accepted=4, excluded=2, invalid=1, inserted=3, changed=0, unchanged=1),
            )
            result = ingest(db, f, source_kind='synthetic_test')
            self.assertEqual(result['inserted'], 0)
            self.assertEqual(result['unchanged'], 4)
            with self.assertRaises(ValueError):
                ingest(db, f)
            m = summarize(db, root / 'outputs')
            self.assertEqual(m['complaints'], 3)
            self.assertEqual(m['timely_share'], 0.5)
            self.assertFalse(m['coverage_verified'])
            with (root / 'outputs/monthly_issue.csv').open() as s:
                self.assertEqual(float(next(csv.DictReader(s))['issue_share']), 1)

    def test_updates_and_schema_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / 'fixture.csv'
            db = root / 'fixture.db'
            for timely, expected in [('No', 0), ('Yes', 1)]:
                with f.open('w', newline='') as s:
                    w = csv.writer(s)
                    w.writerow(FIELDS)
                    w.writerow(['1', '2025-01-01', 'Credit card', '', '', '', '', timely, ''])
                self.assertEqual(ingest(db, f, source_kind='synthetic_test')['changed'], expected)
            f.write_text('unexpected\n1\n')
            self.assertRaises(ValueError, ingest, db, f, source_kind='synthetic_test')
            self.assertEqual(summarize(db, root / 'outputs')['timely_share'], 1)


if __name__ == '__main__':
    unittest.main()
