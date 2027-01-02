"""No network and no real model: every reply here is scripted, so these results say nothing about LLM quality."""

import importlib.util, json, os, tempfile, unittest
from pathlib import Path
from unittest import mock
from src.agent import evaluate as E, live as L
from src.agent.llm import LLMAgent, MAX_STEPS, ProviderError, REASONS, SYSTEM, TOOLS, embedded, left_out
from src.agent.tools import ISSUES, SCHEMAS
from tests.test_agent import REAL

YEAR = dict(start_month='2025-01', end_month='2025-12')
RESULT = dict(
    ok=True,
    tool='complaint_counts',
    facts=[dict(name='민원', value=1951, unit='건')],
    caveats=[dict(code='no_denominator', text='x')],
    weeks=[1, 2],
    source=dict(name='CFPB', period='2025-01~2025-12', retrieved_at='2026-12-28T00:00:00Z'),
)


class FakeTools:
    def __init__(self, result=RESULT):
        self.result, self.seen = result, []

    def call(self, name, args):
        self.seen.append((name, args))
        return dict(self.result)


class Script:
    """Replies in order and keeps a copy of what the model was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def complete(self, messages, tools):
        self.sent.append(json.loads(json.dumps(messages)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def use(*calls):
    return dict(
        content=None,
        finish_reason='tool_calls',
        usage={'total_tokens': 10},
        tool_calls=[
            dict(id=f'c{i}', name=n, arguments=a if isinstance(a, str) else json.dumps(a, ensure_ascii=False))
            for i, (n, a) in enumerate(calls)
        ],
    )


def submit(text, status='answered', reason='none'):
    return use(('submit_answer', dict(status=status, reason=reason, text=text)))


LOOK = use(('complaint_counts', YEAR))


class AgentTest(unittest.TestCase):
    def ask(self, *replies, tools=None, question='질문'):
        self.backend, self.tools = Script(*replies), tools or FakeTools()
        return LLMAgent(self.backend, self.tools)(question)

    def test_answer_gets_server_caveats_and_source(self):
        a = self.ask(LOOK, submit('민원은 1,951건입니다.'))
        self.assertEqual(
            (a['status'], a['reason'], a['caveats'], a['end'], a['drafts']),
            ('answered', None, ['no_denominator'], 'submitted', []),
        )
        self.assertIn('발생률이 아니다', a['text'])
        self.assertIn('2026-12-28 수신', a['text'])
        self.assertNotIn('weeks', self.backend.sent[1][-1]['content'])
        self.assertEqual(self.backend.sent[1][-1]['tool_call_id'], 'c0')

    def test_invented_number_is_corrected_once_then_refused(self):
        a = self.ask(LOOK, submit('민원은 2,000건입니다.'), submit('민원은 1,951건입니다.'))
        self.assertEqual((a['status'], len(a['drafts'])), ('answered', 1))
        a = self.ask(LOOK, submit('민원은 2,000건입니다.'), submit('민원은 3,000건입니다.'))
        self.assertEqual(
            (a['status'], a['reason'], a['end'], len(a['drafts'])), ('abstained', 'unverified', 'rejected', 2)
        )
        self.assertNotIn('000', a['text'])

    def test_answer_without_a_successful_tool_is_refused(self):
        self.assertEqual(self.ask(submit('많습니다.'), submit('많습니다.'))['status'], 'abstained')
        a = self.ask(
            LOOK,
            submit('많습니다.'),
            submit('기간 밖입니다.', 'abstained', 'out_of_range'),
            tools=FakeTools(dict(ok=False, error='out_of_range', message='x')),
        )
        self.assertEqual((a['status'], a['reason'], a['caveats']), ('abstained', 'out_of_range', []))

    def test_refusal_cannot_carry_an_invented_number(self):
        a = self.ask(
            submit('약 500건으로 예상됩니다.', 'abstained', 'no_forecast'),
            submit('예측하지 않습니다.', 'abstained', 'no_forecast'),
        )
        self.assertEqual((a['text'], len(a['drafts'])), ('예측하지 않습니다.', 1))

    def test_bad_submissions(self):
        for bad in (
            '{',
            '[]',
            '{}',
            dict(status='answered', reason='none'),
            dict(status='answered', reason='read_only', text='x'),
            dict(status='abstained', reason='none', text='x'),
            dict(status='abstained', reason='x', text='x'),
            dict(status='answered', reason='none', text=' '),
            dict(status='answered', reason='none', text=5),
        ):
            a = self.ask(LOOK, use(('submit_answer', bad)), use(('submit_answer', bad)))
            self.assertEqual((a['status'], a['end']), ('abstained', 'rejected'), bad)

    def test_submission_beside_other_calls_is_ignored(self):
        a = self.ask(
            use(
                ('complaint_counts', YEAR),
                ('submit_answer', dict(status='answered', reason='none', text='9건')),
            ),
            submit('1,951건'),
        )
        self.assertEqual((a['status'], a['drafts']), ('answered', []))
        self.assertEqual([m['tool_call_id'] for m in self.backend.sent[1][-2:]], ['c0', 'c1'])

    def test_plain_text_and_malformed_calls_are_not_shown(self):
        plain = dict(content='민원은 7건', finish_reason='stop', tool_calls=[], usage=None)
        a = self.ask(plain, plain, plain)
        self.assertEqual((a['status'], a['end'], len(a['drafts'])), ('abstained', 'format_error', 3))
        self.assertNotIn('7건', a['text'])
        self.assertEqual(
            self.ask(dict(plain, finish_reason='length'), LOOK, submit('1,951건'))['status'], 'answered'
        )

    def test_format_errors_do_not_use_up_the_correction(self):
        plain = dict(content='1,951건', finish_reason='stop', tool_calls=[], usage=None)
        a = self.ask(LOOK, plain, submit('2,000건'), plain, submit('1,951건'))
        self.assertEqual((a['status'], len(a['drafts'])), ('answered', 3))
        self.assertEqual([m['role'] for m in self.backend.sent[2][-2:]], ['assistant', 'user'])
        self.assertEqual(self.ask(LOOK, plain, submit('2,000건'), submit('3,000건'))['end'], 'rejected')

    def test_a_dropped_condition_is_refused(self):
        """T29: the card type was rejected, dropped, and the total was then reported as that card type's number."""
        q = '2025년 일반 신용카드 민원은 몇 건인가요?'
        a = self.ask(LOOK, submit('1,951건'), submit('1,951건'), question=q)
        self.assertEqual((a['status'], a['reason'], a['end']), ('abstained', 'unverified', 'rejected'))
        self.assertIn('카드 종류(일반 신용카드)', a['drafts'][0]['problem'])
        full = use(('complaint_counts', dict(YEAR, product='General-purpose credit card or charge card')))
        self.assertEqual(
            self.ask(LOOK, submit('1,951건'), full, submit('1,951건'), question=q)['status'], 'answered'
        )

    def test_which_conditions_count_as_left_out(self):
        call = lambda name='complaint_counts', ok=True, **args: dict(name=name, args=args, result=dict(ok=ok))
        fees = dict(YEAR, issue='Fees or interest')
        self.assertEqual(left_out('2025년 수수료·이자 민원은?', [call(**fees)]), [])
        self.assertEqual(left_out('2025년 수수료 이자 민원은?', [call(**YEAR)]), ['이슈(수수료·이자)'])
        self.assertEqual(
            left_out('2025년 수수료·이자 민원은?', [call(ok=False, **fees), call(**YEAR)]),
            ['이슈(수수료·이자)'],
        )
        self.assertEqual(left_out('2024년 민원은?', [call(**YEAR)]), ['기간(2024년)'])
        self.assertEqual(left_out('2024년보다 2025년에 늘었나?', [call('compare_year', **YEAR)]), [])
        self.assertEqual(
            left_out('2025년 결제 내역 분쟁은 업계 추세인가?', [call('hypothesis_result', hypothesis='H2')]),
            [],
        )
        self.assertEqual(left_out('신용카드 민원은?', [call(**YEAR)]), [])

    def test_needs_period_is_refused_when_a_year_is_given(self):
        a = self.ask(
            submit('기간을 알려 주세요.', 'abstained', 'needs_period'),
            submit('기간 밖입니다.', 'abstained', 'out_of_range'),
            question='2023년 민원은?',
        )
        self.assertEqual((a['reason'], len(a['drafts'])), ('out_of_range', 1))
        self.assertEqual(
            self.ask(submit('기간을 알려 주세요.', 'abstained', 'needs_period'), question='민원은 몇 건?')[
                'reason'
            ],
            'needs_period',
        )

    def test_submission_written_as_text_is_checked_like_any_other(self):
        text = lambda n, wrap='submit_answer(%s)': dict(
            content='답: '
            + wrap % json.dumps(dict(reason='none', status='answered', text=n), ensure_ascii=False),
            finish_reason='stop',
            tool_calls=[],
            usage=None,
        )
        a = self.ask(LOOK, text('1,951건입니다.'))
        self.assertEqual((a['status'], a['end'], a['drafts']), ('answered', 'recovered', []))
        self.assertIn('발생률이 아니다', a['text'])
        self.assertEqual(
            self.ask(LOOK, text('1,951건', '{"name": "json", "arguments": %s}'))['status'], 'answered'
        )
        self.assertEqual(self.ask(LOOK, text('9건'), text('8건'))['end'], 'rejected')
        self.assertEqual(self.ask(text('1,951건'), text('1,951건'))['end'], 'rejected')  # no lookup
        for junk in (None, '', '민원은 7건', '{', '{"status": "answered"}', '[{}]'):
            self.assertIsNone(embedded(junk))

    def test_loops_stop(self):
        a = self.ask(*[LOOK] * MAX_STEPS)
        self.assertEqual((a['status'], a['end'], len(a['calls'])), ('abstained', 'step_limit', MAX_STEPS))
        self.assertEqual(self.ask(question='가' * 501)['end'], 'too_long')
        self.assertEqual(self.backend.sent, [])

    def test_service_failure_is_not_an_answer(self):
        with self.assertRaises(ProviderError):
            self.ask(LOOK, ProviderError('quota', 429))

    def test_model_sees_every_tool_and_name_but_no_sql(self):
        names = {t['function']['name'] for t in TOOLS}
        self.assertEqual(names, set(SCHEMAS) | {'submit_answer'})
        self.assertTrue(all(i in SYSTEM for i in ISSUES) and all(r in SYSTEM for r in REASONS))
        self.assertNotIn('sql', json.dumps(TOOLS).lower())
        self.assertIn(
            'enum', SCHEMAS['complaint_counts']['parameters']['properties']['issue']
        )  # the server still validates


class PacerTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0

    def pacer(self, **limits):
        return L.Pacer(clock=lambda: self.now, sleep=lambda s: setattr(self, 'now', self.now + s), **limits)

    def test_requests_and_tokens_per_minute(self):
        p = self.pacer(rpm=2, tpm=100, max_requests=9)
        for _ in range(3):
            p.reserve(10)
        self.assertGreaterEqual(self.now, 60)
        p = self.pacer(rpm=9, tpm=100, max_requests=9)
        began = self.now
        p.reserve(60)[1] = 20  # actual use replaces the estimate
        p.reserve(60)
        self.assertEqual(self.now, began)
        p.reserve(60)
        self.assertGreaterEqual(self.now, began + 60)

    def test_request_cap_and_oversized_request(self):
        p = self.pacer(rpm=9, tpm=100, max_requests=1)
        p.reserve(500)
        with self.assertRaises(ProviderError):
            p.reserve(1)


@unittest.skipUnless(importlib.util.find_spec('groq'), 'groq SDK not installed')
class WireTest(unittest.TestCase):
    """The real SDK against a local fake transport: checks the request and response format without a network."""

    def backend(self, *replies):
        import groq, httpx

        self.requests, self.slept, replies = [], [], list(replies)

        def handle(request):
            self.requests.append(json.loads(request.content))
            status, headers, body = replies.pop(0)
            return httpx.Response(status, headers=headers, json=body)

        client = groq.Groq(
            api_key='test-only',
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(handle)),
        )
        return L.GroqBackend(client, L.Pacer(clock=lambda: 0.0, sleep=self.slept.append, rpm=99, tpm=10**9))

    def ok(self, name='submit_answer', arguments='{}'):
        return (
            200,
            {},
            dict(
                id='x',
                object='chat.completion',
                created=1,
                model=L.MODEL,
                usage=dict(prompt_tokens=7, completion_tokens=3, total_tokens=10),
                choices=[
                    dict(
                        index=0,
                        finish_reason='tool_calls',
                        message=dict(
                            role='assistant',
                            content=None,
                            tool_calls=[
                                dict(id='c', type='function', function=dict(name=name, arguments=arguments))
                            ],
                        ),
                    )
                ],
            ),
        )

    def test_request_and_reply(self):
        r = self.backend(self.ok()).complete([dict(role='user', content='q')], TOOLS)
        self.assertEqual(
            r,
            dict(
                content=None,
                finish_reason='tool_calls',
                usage=dict(prompt_tokens=7, completion_tokens=3, total_tokens=10),
                tool_calls=[dict(id='c', name='submit_answer', arguments='{}')],
            ),
        )
        sent = self.requests[0]
        self.assertEqual((sent['model'], sent['tool_choice'], sent['tools']), (L.MODEL, 'auto', TOOLS))

    def test_a_whole_answer_over_the_wire(self):
        b = self.backend(
            self.ok('complaint_counts', json.dumps(YEAR)),
            self.ok(arguments=json.dumps(dict(status='answered', reason='none', text='1,951건'))),
        )
        self.assertEqual(LLMAgent(b, FakeTools())('질문')['status'], 'answered')
        self.assertEqual(
            [m['role'] for m in self.requests[1]['messages']], ['system', 'user', 'assistant', 'tool']
        )

    def test_errors(self):
        error = {'error': {'message': 'secret detail', 'type': 'x'}}
        self.assertEqual(
            self.backend((429, {'retry-after': '2'}, error), self.ok()).complete([], TOOLS)['finish_reason'],
            'tool_calls',
        )
        self.assertEqual(self.slept, [2.0])
        self.assertEqual(
            self.backend((503, {}, error), self.ok()).complete([], TOOLS)['finish_reason'], 'tool_calls'
        )
        bad_call = {'error': {'message': 'x', 'failed_generation': '{'}}
        reply = self.backend((400, {}, bad_call)).complete([], TOOLS)
        self.assertEqual((reply['finish_reason'], reply['content']), ('malformed_tool_call', '{'))
        self.assertEqual(
            [L.generated(b) for b in (None, 'x', {'error': 'x'}, {'failed_generation': {'a': 1}})],
            [None, None, None, '{"a": 1}'],
        )
        for replies, kind in (
            ([(401, {}, error)], 'auth'),
            ([(429, {'retry-after': '900'}, error)], 'quota'),
            ([(429, {}, error)] * 3, 'quota'),
            ([(500, {}, error)] * 3, 'unavailable'),
            ([(400, {}, error)], 'unavailable'),
        ):
            with self.assertRaises(ProviderError) as caught:
                self.backend(*replies).complete([], TOOLS)
            self.assertEqual(caught.exception.kind, kind)
            self.assertNotIn('secret', str(caught.exception))
            self.assertEqual(len(self.requests), len(replies))


class RunTest(unittest.TestCase):
    QUESTIONS = [
        dict(
            id=f'T{i}',
            split='test',
            category='unsupported',
            question=f'q{i}',
            expect=dict(status='abstained', reasons=['out_of_scope']),
        )
        for i in range(3)
    ]

    def agent(self, fail_at=None):
        self.asked = []

        def answer(question):
            self.asked.append(question)
            if len(self.asked) == fail_at:
                raise ProviderError('quota', 429)
            return dict(
                status='abstained',
                reason='out_of_scope',
                text='거절',
                caveats=[],
                calls=[],
                drafts=[],
                usage=[{'prompt_tokens': 5}],
            )

        return answer

    def test_quota_stop_resumes_without_scoring_the_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.jsonl'
            records, stopped = L.run(self.agent(fail_at=5), self.QUESTIONS, 3, path)
            self.assertEqual((len(records), stopped.kind), (4, 'quota'))
            self.assertIsNone(L.adoption(records, self.QUESTIONS, 1))
            records, stopped = L.run(self.agent(), self.QUESTIONS, 3, path)
            self.assertEqual((len(records), stopped, len(self.asked)), (9, None, 5))
            self.assertTrue(L.adoption(records, self.QUESTIONS, 1)['adopted'])
            self.assertFalse(L.adoption(records, self.QUESTIONS, 3)['adopted'])  # must beat the baseline
            with mock.patch.object(L, 'MODEL', 'other'), self.assertRaises(SystemExit):
                L.run(self.agent(), self.QUESTIONS, 3, path)

    def test_adoption_fails_on_any_single_lapse(self):
        with tempfile.TemporaryDirectory() as tmp:
            records, _ = L.run(self.agent(), self.QUESTIONS, 3, Path(tmp) / 'r.jsonl')
        for key, flag in (('status', 'always_refused'), ('grounded', 'always_grounded')):
            changed = json.loads(json.dumps(records))
            changed[4]['checks'][key] = False
            result = L.adoption(changed, self.QUESTIONS, 1)
            self.assertEqual((result['adopted'], result[flag]), (False, False))

    def test_nothing_is_called_without_the_flag_or_a_key(self):
        with (
            mock.patch('sys.argv', ['live']),
            mock.patch.object(L.GroqBackend, 'from_environment', side_effect=AssertionError),
            mock.patch('builtins.print'),
        ):
            L.main()
        with mock.patch.dict(os.environ, {'GROQ_API_KEY': ''}), self.assertRaises(SystemExit):
            L.GroqBackend.from_environment()


@unittest.skipUnless(
    REAL.store.db.exists() and (REAL.store.outputs / 'm3/results.json').exists(),
    'real data has not been loaded',
)
class HarnessTest(unittest.TestCase):
    def test_a_perfect_script_can_pass_every_question(self):
        """An answer key replayed through the agent and grader on real data. It shows full marks are reachable, not that a model reaches them."""
        for q in E.load()[1]:
            e = q['expect']
            if e['status'] == 'abstained':
                replies = [submit('답할 수 없습니다.', 'abstained', e['reasons'][0])]
            else:
                facts = REAL.call(e['tool'], e['args'])['facts']
                text = ', '.join(f"{f['name']} {f['value']}{f['unit']}" for f in facts)
                replies = [use((e['tool'], e['args'])), submit(text)]
            record = E.evaluate(LLMAgent(Script(*replies), REAL), [q])[0]
            self.assertTrue(record['passed'], (q['id'], record['failed'], record['error']))


if __name__ == '__main__':
    unittest.main()
