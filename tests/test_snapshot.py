"""Synthetic fixtures only. These tests say nothing about the real CFPB data."""

import csv, io, sqlite3, tempfile, unittest, zipfile
from datetime import date
from pathlib import Path
from src.pipeline import ingest, ingest_snapshot, summarize
from src.quality import named_queries, run
from src.snapshot import HEADER, SnapshotError, extract

START, END = date(2024, 1, 1), date(2025, 12, 31)


def row(
    cid, day='2024-05-01', product='Credit card', issue='Synthetic, "quoted" issue', timely='Yes', sent=None
):
    return [
        day,
        product,
        'Synthetic sub-product',
        issue,
        '',
        '',
        'Synthetic company',
        '',
        '000XX',
        '',
        'Web',
        sent or day,
        'Closed with explanation',
        timely,
        str(cid),
    ]


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'test.db'

    def zip(self, rows, header=HEADER, name='source.zip'):
        text = io.StringIO()
        writer = csv.writer(text, lineterminator='\n')
        writer.writerow(header)
        writer.writerows(rows)
        path = self.root / name
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('complaints.csv', text.getvalue())
        return path

    def extract(self, rows, api_count=None, out='raw', **kw):
        return extract(self.zip(rows, **kw), self.root / out, START, END, api_count)

    def load(self, folder):
        return ingest_snapshot(self.db, folder, source_kind='synthetic_test')

    def test_filter_boundaries_and_product(self):
        rows = [
            row(1, '2023-12-31'),
            row(2, '2024-01-01'),
            row(3, '2025-12-31'),
            row(4, '2026-01-01'),
            row(5, product='Prepaid card'),
            row(6, product='Credit card or prepaid card'),
        ]
        _, m = self.extract(rows, api_count=2)
        self.assertEqual((m['records_scanned'], m['rows'], m['coverage_verified']), (6, 2, True))

    def test_coverage_needs_a_matching_independent_count(self):
        self.assertFalse(self.extract([row(1)])[1]['coverage_verified'])
        self.assertFalse(self.extract([row(1)], api_count=2)[1]['coverage_verified'])

    def test_schema_drift_and_bad_records_stop_extraction(self):
        for rows, kw in [
            ([row(1)], {'header': HEADER[:-1] + ['ID']}),
            ([row(1, day='05/01/2024')], {}),
            ([row(1), row(1)], {}),
        ]:
            with self.assertRaises(SnapshotError):
                self.extract(rows, **kw)
        self.assertFalse(list(self.root.glob('raw/*/manifest.json')))

    def test_partial_download_is_rejected(self):
        path = self.zip([row(i) for i in range(500)])
        whole = path.read_bytes()
        path.write_bytes(whole[: len(whole) // 2])
        with self.assertRaises(SnapshotError):
            extract(path, self.root / 'raw', START, END)
        damaged = bytearray(whole)
        damaged[len(whole) // 3] ^= 0xFF
        path.write_bytes(damaged)
        with self.assertRaises(SnapshotError):
            extract(path, self.root / 'raw', START, END)
        self.assertFalse(list(self.root.glob('raw/*/manifest.json')))

    def test_replay_change_and_withdrawal(self):
        first, _ = self.extract([row(1, timely='No'), row(2)], api_count=2, out='a')
        self.assertEqual(self.load(first)['inserted'], 2)
        self.assertEqual(self.load(first)['unchanged'], 2)
        self.assertTrue(summarize(self.db, self.root / 'out')['coverage_verified'])
        # ID 1 is revised and ID 2 has been withdrawn by the source
        second, _ = self.extract([row(1, timely='Yes')], api_count=1, out='b')
        result = self.load(second)
        self.assertEqual((result['changed'], result['db_rows'], result['coverage_verified']), (1, 2, False))
        self.assertFalse(summarize(self.db, self.root / 'out')['coverage_verified'])

    def test_invalid_row_or_edited_file_loads_nothing(self):
        folder, m = self.extract([row(1), row(2, timely='Maybe')])
        with self.assertRaises(ValueError):
            self.load(folder)
        (folder / m['file']).write_text('edited')
        with self.assertRaises(ValueError):
            self.load(folder)
        with self.assertRaises(ValueError):
            summarize(self.db, self.root / 'out')  # no import was recorded

    def test_filtered_export_format(self):
        """Filtered CFPB exports use timestamps and the text None; both official formats must load alike."""
        path = self.root / 'export.csv'
        values = ['None' if v == '' else v for v in row(1, '2024-01-01T23:36:36.000Z', timely='')]
        with path.open('w', newline='') as f:
            csv.writer(f).writerows([HEADER, values])
        self.assertEqual(ingest(self.db, path, source_kind='synthetic_test')['accepted'], 1)
        metrics = summarize(self.db, self.root / 'out')
        self.assertEqual(
            (metrics['min_date'], metrics['known_response'], metrics['timely_share']), ('2024-01-01', 0, None)
        )

    def test_all_rows_invalid_is_an_error(self):
        path = self.root / 'export.csv'
        with path.open('w', newline='') as f:
            csv.writer(f).writerows([HEADER, row(1, day='not a date')])
        with self.assertRaises(ValueError):
            ingest(self.db, path, source_kind='synthetic_test')

    def test_quality_checks_detect_problems(self):
        # sent before received, and one missing day between the two complaints
        folder, _ = self.extract([row(1, '2024-05-01'), row(2, '2024-05-03', sent='2024-05-02')])
        self.load(folder)
        checks = run(self.db, folder, self.root / 'q')
        self.assertEqual(
            {k: v for k, v in checks.items() if v},
            {'sent before received': 1, 'calendar days without data': 1},
        )
        db = sqlite3.connect(self.db)
        db.execute("UPDATE complaints SET issue='tampered' WHERE complaint_id='1'")
        db.commit()
        db.close()
        self.assertEqual(
            run(self.db, folder, self.root / 'q')['raw rows missing or different in complaints'], 1
        )
        with (self.root / 'q/field_profile.csv').open(encoding='utf-8') as f:
            profile = {r['field']: r for r in csv.DictReader(f)}
        self.assertEqual(
            (profile['State']['missing'], profile['Date received']['observed_type']), ('2', 'date')
        )

    def test_named_query_parser(self):
        self.assertEqual(
            named_queries('-- intro\n-- name: a\nSELECT 1;\n\n-- name: b\n-- note\nSELECT 2;'),
            {'a': 'SELECT 1;', 'b': '-- note\nSELECT 2;'},
        )


if __name__ == '__main__':
    unittest.main()
