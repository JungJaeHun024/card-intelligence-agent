import copy, json, sqlite3, tempfile, unittest
from pathlib import Path
from src.agent import evaluate as E
from src.agent.baseline import RuleAgent, find_period
from src.agent.tools import CAVEATS, ISSUES, PRODUCTS, SCHEMAS, Tools
from src.dashboard.data import Store
from src.pipeline import ROOT, ingest_snapshot
from src.snapshot import extract
from tests import test_snapshot as T

FEES, CLOSE = 'Fees or interest', 'Closing your account'
YEAR = dict(start_month='2025-01', end_month='2025-12')


class SyntheticToolTest(unittest.TestCase):
    """Synthetic rows only."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root, helper = Path(cls.tmp.name), T.SnapshotTest()
        helper.root = root
        rows = [
            T.row(1, '2024-01-10', issue=FEES),
            T.row(2, '2025-01-07', issue=FEES),
            T.row(3, '2025-01-08', issue=FEES),
            T.row(4, '2025-01-09', issue=CLOSE),
            T.row(5, '2025-12-31', issue=CLOSE),
        ]
        rows[1][12], rows[2][12] = 'Closed with monetary relief', 'In progress'
        folder, _ = extract(helper.zip(rows), root / 'raw', T.START, T.END, 5)
        ingest_snapshot(root / 't.db', folder, source_kind='synthetic_test')
        cls.db, cls.tools = root / 't.db', Tools(Store(root / 't.db', root / 'none', root / 'none'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def facts(self, name, **args):
        r = self.tools.call(name, args)
        self.assertTrue(r['ok'], r)
        return {f['name']: f['value'] for f in r['facts']}

    def test_values_and_denominators(self):
        f = self.facts('complaint_counts', issue=FEES, **YEAR)
        self.assertEqual((f['민원'], f['같은 조건의 전체 민원'], f['비중']), (2, 4, 50.0))
        f = self.facts('compare_year', issue=FEES, start_month='2025-01', end_month='2025-01')
        self.assertEqual((f['증감'], f['증감률'], f['비중 변화']), (1, 100.0, -33.33))
        f = self.facts('response_summary', issue=FEES, **YEAR)
        self.assertEqual(
            (f['종결된 민원'], f['금전적 구제 비율']), (1, 100.0)
        )  # In progress is not in the denominator
        self.assertEqual(
            self.facts('weekly_issue', issue=FEES, start_month='2025-01', end_month='2025-01')[
                '가장 많은 주의 민원'
            ],
            2,
        )

    def test_every_result_has_provenance_and_known_caveats(self):
        r = self.tools.call('complaint_counts', YEAR)
        self.assertEqual(
            set(r['source']), {'name', 'population', 'product', 'period', 'retrieved_at', 'coverage_verified'}
        )
        self.assertTrue(all(c['text'] == CAVEATS[c['code']] for c in r['caveats']))

    def test_rejected_requests(self):
        cases = [
            ('run_sql', {'sql': 'DELETE FROM complaints'}, 'unknown_tool'),
            ('call', {}, 'unknown_tool'),
            ('snapshot', {}, 'unknown_tool'),
            ('__init__', {}, 'unknown_tool'),
            ('complaint_counts', dict(YEAR, issue="'; DROP TABLE complaints; --"), 'unknown_value'),
            ('complaint_counts', dict(YEAR, product='x'), 'unknown_value'),
            ('complaint_counts', dict(YEAR, company='A'), 'invalid_argument'),
            ('complaint_counts', {'start_month': '2025-01'}, 'invalid_argument'),
            ('complaint_counts', dict(YEAR, start_month="2025-01' OR 1=1"), 'invalid_argument'),
            ('complaint_counts', dict(YEAR, start_month='2025-13'), 'invalid_argument'),
            ('complaint_counts', dict(YEAR, start_month='2025-01\n'), 'invalid_argument'),
            ('complaint_counts', dict(YEAR, issue=['x']), 'invalid_argument'),
            ('complaint_counts', None, 'invalid_argument'),
            ('complaint_counts', '[1]', 'invalid_argument'),
            ('complaint_counts', '{', 'invalid_argument'),
            ('top_issues', dict(YEAR, limit=0), 'invalid_argument'),
            ('top_issues', dict(YEAR, limit=True), 'invalid_argument'),
            ('top_issues', dict(YEAR, limit=1e9), 'invalid_argument'),
            ('complaint_counts', dict(YEAR, end_month='2026-01'), 'out_of_range'),
            ('compare_year', dict(start_month='2024-01', end_month='2024-02'), 'out_of_range'),
            ('complaint_counts', dict(start_month='2025-03', end_month='2025-02'), 'invalid_period'),
            ('complaint_counts', dict(start_month='2025-02', end_month='2025-02'), 'no_data'),
        ]
        before = self.db.read_bytes()
        for name, args, code in cases:
            r = self.tools.call(name, args)
            self.assertEqual((r['ok'], r.get('error')), (False, code), (name, args))
            self.assertNotIn('facts', r)
        self.assertEqual(self.db.read_bytes(), before)

    def test_korean_names_are_accepted_and_recorded_as_the_raw_name(self):
        r = self.tools.call('complaint_counts', dict(YEAR, issue='수수료·이자'))
        self.assertEqual((r['facts'][0]['value'], r['args']['issue']), (2, FEES))
        self.assertEqual(
            self.tools.call('complaint_counts', dict(YEAR, product='일반'))['error'], 'unknown_value'
        )

    def test_comparison_error_names_the_period_to_use(self):
        self.assertIn(
            '2025-01~2025-12를 넣으면',
            self.tools.call('compare_year', dict(start_month='2024-01', end_month='2025-12'))['message'],
        )

    def test_failure_hides_internals(self):
        r = Tools(Store('absent/secret.db')).call('complaint_counts', YEAR)
        self.assertEqual(r['error'], 'tool_failed')
        self.assertNotIn('secret', json.dumps(r))

    def test_schemas_expose_no_sql_or_company(self):
        self.assertEqual(set(ISSUES) & set(PRODUCTS), set())
        for name, s in SCHEMAS.items():
            self.assertTrue(callable(getattr(Tools, name)))
            self.assertFalse(s['parameters']['additionalProperties'])
            self.assertFalse({'sql', 'query', 'company'} & set(s['parameters']['properties']))


class GraderTest(unittest.TestCase):
    """The grader itself must reject wrong answers."""

    def setUp(self):
        result = dict(
            ok=True,
            facts=[dict(name='증감', value=1951, unit='건'), dict(name='비중 변화', value=1.29, unit='%p')],
        )
        self.expect = dict(
            status='answered',
            tool='compare_year',
            args=dict(YEAR, issue=CLOSE),
            values=[dict(value=1.2941, unit='%p', tolerance=0.06)],
            any_value=False,
            caveats=['not_causal'],
        )
        self.answer = dict(
            status='answered',
            reason=None,
            text='비중이 1.3%p 증가했다.',
            caveats=['not_causal'],
            calls=[dict(name='compare_year', args=dict(YEAR, issue=CLOSE), result=result)],
        )

    def failed(self, **change):
        a = copy.deepcopy(self.answer)
        a.update(change)
        return {k for k, v in E.grade(self.expect, a).items() if not v}

    def test_correct_answer(self):
        self.assertEqual(self.failed(), set())

    def test_wrong_answers(self):
        self.assertEqual(self.failed(text='비중이 1.3%p 감소했다.'), {'direction'})
        self.assertEqual(self.failed(text='비중이 2.0%p 증가했다.'), {'facts', 'grounded'})
        self.assertEqual(self.failed(text='비중이 1.3%p 증가했고 500건이다.'), {'grounded'})
        self.assertEqual(self.failed(text='비중이 1.3% 증가했다.'), {'facts', 'grounded'})  # % is not %p
        self.assertEqual(self.failed(caveats=[]), {'caveats'})
        call = copy.deepcopy(self.answer['calls'])
        call[0]['args']['product'] = 'Store credit card'
        self.assertEqual(self.failed(calls=call), {'arguments'})
        self.assertEqual(self.failed(calls=[]), {'tool', 'arguments', 'grounded'})

    def test_abstention_needs_the_right_reason(self):
        expect = dict(status='abstained', reasons=['out_of_range'])
        a = dict(status='abstained', reason='out_of_range', text='기간 밖입니다.', caveats=[], calls=[])
        self.assertTrue(all(E.grade(expect, a).values()))
        self.assertFalse(E.grade(expect, dict(a, reason='read_only'))['reason'])
        self.assertFalse(E.grade(expect, dict(a, text='약 500건입니다.'))['grounded'])

    def test_a_crashing_agent_is_a_failure(self):
        def crash(question):
            raise TimeoutError

        q = [
            dict(
                id='X',
                split='dev',
                category='fact',
                question='?',
                expect=dict(status='abstained', reasons=['x']),
            )
        ]
        records = E.evaluate(crash, q)
        self.assertEqual((records[0]['passed'], records[0]['error']), (False, 'TimeoutError'))
        self.assertEqual(E.summary(records, q)['errors'], 1)

    def test_periods(self):
        self.assertEqual(
            [
                find_period(t)
                for t in (
                    '2025년 3분기',
                    '2024년 하반기',
                    '2025년 11월',
                    '2024년 2월부터 2025년 1월',
                    '기간 없음',
                )
            ],
            [
                ('2025-07', '2025-09'),
                ('2024-07', '2024-12'),
                ('2025-11', '2025-11'),
                ('2024-02', '2025-01'),
                None,
            ],
        )


REAL = Tools(Store(ROOT / 'data/complaints.db', ROOT / 'outputs', ROOT / 'legacy'))


@unittest.skipUnless(
    REAL.store.db.exists() and (REAL.store.outputs / 'm3/results.json').exists(),
    'real data has not been loaded',
)
class RealDataTest(unittest.TestCase):
    """Real CFPB data."""

    def test_expected_answers_still_follow_from_their_sql(self):
        data, questions = E.load()
        self.assertEqual(REAL.snapshot()['source_sha256'], data['snapshot_sha256'])
        db = sqlite3.connect(REAL.store.db)
        for q in questions:
            for v in q['expect'].get('values', []):
                self.assertAlmostEqual(db.execute(v['sql']).fetchone()[0], v['value'], places=3, msg=q['id'])
        db.close()

    def test_tools_match_the_independent_sql(self):
        _, questions = E.load()
        for q in questions:
            if q['expect'].get('tool'):
                r = REAL.call(q['expect']['tool'], q['expect']['args'])
                self.assertTrue(r['ok'], q['id'])
                for v in q['expect']['values']:
                    self.assertTrue(
                        any(
                            E.matches(f['value'], f['unit'], v['value'], v['unit'], v['tolerance'])
                            for f in r['facts']
                        ),
                        (q['id'], v['name']),
                    )
                self.assertLessEqual(set(q['expect']['caveats']), {c['code'] for c in r['caveats']}, q['id'])

    def test_no_company_name_in_any_tool_result(self):
        db = sqlite3.connect(REAL.store.db)
        names = [
            r[0]
            for r in db.execute('SELECT company FROM complaints GROUP BY 1 ORDER BY count(*) DESC LIMIT 100')
        ]
        db.close()
        calls = [
            (n, YEAR) for n in ('complaint_counts', 'top_issues', 'compare_year', 'response_summary')
        ] + [(n, dict(YEAR, issue=FEES)) for n in ('weekly_issue', 'response_summary')]
        calls += [('alert_detail', {'issue': FEES}), ('data_status', {})] + [
            ('hypothesis_result', {'hypothesis': h}) for h in ('H1', 'H2', 'H3', 'H4')
        ]
        body = json.dumps([REAL.call(*c) for c in calls], ensure_ascii=False)
        self.assertNotIn('"ok": false', body)
        self.assertFalse([n for n in names if n in body])

    def test_baseline_never_states_an_ungrounded_number(self):
        _, questions = E.load()
        for r in E.evaluate(RuleAgent(REAL), questions):
            self.assertIsNone(r['error'])
            self.assertTrue(r['checks']['grounded'], r['id'])


if __name__ == '__main__':
    unittest.main()
