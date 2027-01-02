import json, tempfile, unittest
from pathlib import Path

try:
    from src.dashboard import app as D
except ImportError:
    raise unittest.SkipTest('install requirements-dashboard.txt to run these')
from src.dashboard.data import DataMissing, Store, period, year_before
from src.pipeline import ROOT, ingest_snapshot
from src.snapshot import extract
from tests import test_snapshot as T


def text(component):
    """All text inside a Dash component tree."""
    if component is None:
        return ''
    if isinstance(component, (list, tuple)):
        return ' '.join(map(text, component))
    if hasattr(component, 'children') or hasattr(component, 'to_plotly_json'):
        return text(getattr(component, 'children', None))
    return str(component)


class SyntheticDashboardTest(unittest.TestCase):
    """Synthetic rows only."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        helper = T.SnapshotTest()
        helper.root = root
        rows = [
            T.row(1, '2024-03-05', issue='A'),
            T.row(2, '2025-03-04', issue='A'),
            T.row(3, '2025-03-05', issue='A', timely='No'),
            T.row(4, '2025-03-20', issue='B'),
            T.row(5, '2025-04-30', issue='B'),
        ]
        rows[1][12] = 'Closed with monetary relief'
        rows[4][12] = 'In progress'
        folder, _ = extract(helper.zip(rows), root / 'raw', T.START, T.END, 5)
        ingest_snapshot(root / 't.db', folder, source_kind='synthetic_test')
        cls.root, cls.store = root, Store(root / 't.db', root / 'none', root / 'none')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def q(self, name, first='2025-03', last='2025-04', **kw):
        start, end = period(first, last)
        return self.store.query(name, start=start, end=end, **{'product': '', **kw})

    def test_totals_and_denominators(self):
        self.assertEqual(
            self.q('totals')[0], dict(complaints=4, relief=1, closed=3, timely=3, timely_known=4)
        )
        self.assertEqual(self.q('totals', product='missing')[0]['complaints'], 0)

    def test_parts_add_up(self):
        for name in ('monthly', 'issue_mix'):
            self.assertEqual(sum(r['complaints'] for r in self.q(name)), 4)
        self.assertAlmostEqual(sum(r['share'] for r in self.q('issue_mix')), 1)

    def test_weekly_keeps_zero_weeks_and_only_complete_ones(self):
        weeks = self.q('weekly_issue', '2025-03', '2025-03', issue='A')
        self.assertEqual(
            [(r['week'], r['complaints']) for r in weeks],
            [('2025-03-03', 2), ('2025-03-10', 0), ('2025-03-17', 0), ('2025-03-24', 0)],
        )

    def test_dates(self):
        self.assertEqual(period('2024-02', '2024-02'), ('2024-02-01', '2024-02-29'))
        self.assertEqual(year_before('2025-01', '2025-12'), ('2024-01', '2024-12'))
        self.assertEqual(D.months_between('2024-11', '2025-02'), ['2024-11', '2024-12', '2025-01', '2025-02'])

    def test_overview_compares_with_the_same_months_a_year_earlier(self):
        page = text(D.render(self.store, '/', '2025-03', '2025-04', '', None))
        self.assertIn('+300.0% · 전년 동기 2024-03~2024-04', page)
        self.assertIn(
            '전년 동기 데이터 없음', text(D.render(self.store, '/', '2024-03', '2024-04', '', None))
        )

    def test_states(self):
        page = lambda *a, s=self.store: text(D.render(s, *a))
        self.assertIn('시작 월이 종료 월보다 늦습니다', page('/', '2025-04', '2025-03', '', 'A'))
        self.assertIn('해당하는 민원이 없습니다', page('/', '2025-01', '2025-01', '', 'A'))
        self.assertIn('해당하는 민원이 없습니다', page('/issues', '2024-03', '2024-03', '', 'B'))
        self.assertIn('이슈를 선택하세요', page('/issues', '2025-03', '2025-03', '', None))
        self.assertIn('src.analysis', page('/statistics', None, None, '', 'A'))
        self.assertIn('src.quality', page('/quality', None, None, '', None))
        self.assertIn('보관 파일이 없습니다', page('/ai', None, None, '', None))
        self.assertIn('페이지를 찾을 수 없습니다', page('/nope', None, None, '', None))
        missing = Store(self.root / 'absent.db')
        self.assertIn('데이터베이스가 없습니다', page('/', '2025-03', '2025-03', '', None, s=missing))
        self.assertIsNotNone(D.create_app(missing).layout)

    def test_unexpected_failure_is_shown_without_details(self):
        class Broken(Store):
            def query(self, *a, **k):
                raise RuntimeError('secret path')

        with self.assertLogs(level='ERROR'):
            page = text(D.render(Broken(), '/', '2025-03', '2025-03', '', None))
        self.assertIn('화면을 만들지 못했습니다', page)
        self.assertNotIn('secret', page)

    def test_ask_page_and_failures(self):
        from src.agent.llm import ProviderError

        self.assertIn('꺼져 있습니다', text(D.ask_page(None)))
        turn = dict(
            question='그럼 2024년은?',
            understood='2024년 민원은?',
            status='answered',
            reason=None,
            text='답',
            calls=[
                dict(
                    name='complaint_counts',
                    args={'start_month': '2024-01'},
                    ok=True,
                    facts=[dict(name='민원', value=1951, unit='건')],
                )
            ],
        )
        shown = text(D.turn_view(turn))
        for part in ('그럼 2024년은?', '이렇게 이해했습니다: 2024년 민원은?', '1,951건', '2024-01'):
            self.assertIn(part, shown)
        self.assertIn(
            '답변하지 않음 · 미래 예측 요구',
            text(D.turn_view(dict(turn, status='abstained', reason='no_forecast', calls=[]))),
        )

        self.assertNotIn(
            '답변하지 않음',
            text(D.turn_view(dict(turn, status='abstained', reason='needs_period', calls=[]))),
        )
        self.assertIn('안녕하세요', text(D.ask_page(True)))
        self.assertIn('1,951건', text(D.ask_page(True, [turn])))

        class Chat:
            def ask(self, question, turns):
                if isinstance(turn_or_error, Exception):
                    raise turn_or_error
                return turn_or_error

        turn_or_error = turn
        self.assertEqual(D.answer(Chat(), '질문', [turn]), ([turn, turn], D.no_update, ''))
        self.assertIs(D.answer(Chat(), ' ', None)[0], D.no_update)
        turn_or_error = ProviderError('quota')
        self.assertEqual(D.answer(Chat(), '질문', None)[1:], ('질문', D.FAILURES['quota']))
        turn_or_error = RuntimeError('secret key')
        with self.assertLogs(level='ERROR') as log:
            self.assertNotIn('secret', D.answer(Chat(), '질문', None)[2])
        self.assertNotIn('secret', str(log.output))

    def test_read_only(self):
        import sqlite3
        from unittest import mock

        with (
            mock.patch.dict('src.dashboard.data.QUERIES', {'write': 'DELETE FROM complaints'}),
            self.assertRaises(sqlite3.OperationalError),
        ):
            self.store.query('write')


REAL = Store(ROOT / 'data/complaints.db', ROOT / 'outputs', ROOT / 'legacy')


@unittest.skipUnless(
    REAL.db.exists() and (REAL.outputs / 'm3/results.json').exists(), 'real data has not been loaded'
)
class RealDataReconciliationTest(unittest.TestCase):
    """Real CFPB data: dashboard SQL against the independently produced Phase 1 and M3 files."""

    def test_matches_phase1_and_m3(self):
        full = dict(start='2024-01-01', end='2025-12-31', product='')
        phase1 = {r['month']: r['complaints'] for r in REAL.table('phase1/monthly_volume.csv', '')}
        self.assertEqual({r['month']: r['complaints'] for r in REAL.query('monthly', **full)}, phase1)
        year = {
            r['issue']: r['complaints'] for r in REAL.query('issue_mix', **dict(full, start='2025-01-01'))
        }
        self.assertEqual(year, {r['issue']: r['n_2025'] for r in REAL.table('phase1/issue_by_year.csv', '')})
        relief = {r['issue']: r['relief'] for r in REAL.table('m3/h3_relief_by_issue.csv', '')}
        self.assertEqual(REAL.query('totals', **full)[0]['relief'], sum(relief.values()))
        for issue in relief:
            r = {x['response']: x['issue_complaints'] for x in REAL.query('responses', issue=issue, **full)}
            self.assertEqual(r['Closed with monetary relief'], relief[issue])
        series = [r for r in REAL.table('m3/h4_series.csv', '') if r['issue'] == 'Fees or interest']
        self.assertEqual(
            [
                (r['week'], r['complaints'])
                for r in REAL.query('weekly_issue', issue='Fees or interest', **full)
            ],
            [(r['week'][:10], r['complaints']) for r in series],
        )

    def test_every_page_renders_and_names_no_company(self):
        import sqlite3

        db = sqlite3.connect(REAL.db)
        companies = [
            r[0]
            for r in db.execute('SELECT company FROM complaints GROUP BY 1 ORDER BY count(*) DESC LIMIT 100')
        ]
        issues = [r['issue'] for r in REAL.query('issues')]
        db.close()
        states = [(p, '2025-01', '2025-12', '', issues[0]) for p in D.RENDER] + [
            (p, '2024-01', '2024-01', 'Store credit card', i)
            for p in ('/issues', '/statistics')
            for i in issues
        ]
        for state in states:
            page = D.render(REAL, *state)
            words = text(page)
            self.assertNotIn('화면을 만들지 못했습니다', words, state)
            self.assertNotIn('아직 표시할 데이터가 없습니다', words, state)
            body = json.dumps(page, default=lambda c: c.to_plotly_json())
            self.assertFalse([c for c in companies if c in body], state)


if __name__ == '__main__':
    unittest.main()
