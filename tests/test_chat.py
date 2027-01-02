"""Scripted replies only, no network: these results say nothing about how well a real model rewrites questions."""

import json, unittest
from src.agent.llm import LLMAgent, ProviderError
from src.chat import MAX_TRIES, Conversation
from tests.test_llm import LOOK, FakeTools, Script, submit, use

ANSWER = (LOOK, submit('민원은 1,951건입니다.'))
ANSWER_2024 = (use(('complaint_counts', dict(start_month='2024-01', end_month='2024-12'))), ANSWER[1])


def rewrite(text):
    return use(('rewrite_question', dict(question=text)))


class ChatTest(unittest.TestCase):
    def chat(self, *replies):
        self.backend = Script(*replies)
        return Conversation(LLMAgent(self.backend, FakeTools()), self.backend)

    def test_first_question_reaches_the_agent_unchanged(self):
        turn = self.chat(*ANSWER).ask(' 2025년 민원은? ')
        self.assertEqual(
            (turn['status'], turn['understood'], len(self.backend.sent)), ('answered', '2025년 민원은?', 2)
        )
        self.assertEqual(self.backend.sent[0][1]['content'], '2025년 민원은?')

    def test_follow_up_is_completed_and_looked_up_again(self):
        c = self.chat(*ANSWER, rewrite('2024년 민원은 몇 건인가요?'), *ANSWER_2024)
        first = c.ask('2025년 민원은?')
        turn = c.ask('그럼 2024년은?', [first])
        self.assertEqual(
            (turn['question'], turn['understood'], turn['status']),
            ('그럼 2024년은?', '2024년 민원은 몇 건인가요?', 'answered'),
        )
        seen = self.backend.sent[2][1]['content']
        self.assertIn('2025-01', seen)
        self.assertNotIn('주의:', seen)
        self.assertEqual([m['content'] for m in self.backend.sent[3][1:]], ['2024년 민원은 몇 건인가요?'])
        json.dumps(turn)

    def test_number_from_an_old_answer_cannot_be_reused_without_a_lookup(self):
        c = self.chat(
            *ANSWER, rewrite('민원 건수를 다시 알려줘'), submit('1,951건입니다.'), submit('1,951건입니다.')
        )
        turn = c.ask('다시 말해줘', [c.ask('2025년 민원은?')])
        self.assertEqual((turn['status'], turn['reason']), ('abstained', 'unverified'))

    def test_bad_rewrites_are_retried_then_the_user_is_asked(self):
        plain = dict(content='2024년은 100건', finish_reason='stop', usage={}, tool_calls=[])
        c = self.chat(
            *ANSWER, plain, rewrite('1,951건 중 2024년은?'), rewrite('2024년 민원은?'), *ANSWER_2024
        )
        first = c.ask('2025년 민원은?')
        self.assertEqual(c.ask('2024년은?', [first])['understood'], '2024년 민원은?')
        for bad in (
            plain,
            rewrite(' '),
            rewrite('가' * 501),
            use(('rewrite_question', '{')),
            use(('complaint_counts', {})),
        ):
            turn = self.chat(*[bad] * MAX_TRIES).ask('2024년은?', [first])
            self.assertEqual(
                (turn['reason'], turn['calls'], len(self.backend.sent)), ('unclear', [], MAX_TRIES)
            )

    def test_only_recent_turns_are_sent_and_long_questions_cost_nothing(self):
        turns = [
            dict(
                question='q',
                understood=f'질문{i}',
                status='abstained',
                reason='needs_period',
                text='기간을 알려 주세요.',
                calls=[],
            )
            for i in range(5)
        ]
        self.chat(rewrite('2025년 민원은?'), *ANSWER).ask('2025년이요', turns)
        sent = self.backend.sent[0][1]['content']
        self.assertNotIn('질문1', sent)
        self.assertIn('질문2', sent)
        self.assertEqual(self.chat().ask('가' * 501, turns)['status'], 'abstained')

    def test_service_failure_is_raised(self):
        with self.assertRaises(ProviderError):
            self.chat(ProviderError('quota')).ask('2025년 민원은?')


if __name__ == '__main__':
    unittest.main()
