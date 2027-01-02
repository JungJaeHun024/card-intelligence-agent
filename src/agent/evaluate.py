"""평가 문항으로 Agent를 채점한다: python -m src.agent.evaluate [--split dev|test|check|all]

Agent는 질문을 받아 dict(status, reason, text, caveats, calls)를 돌려주는 함수다. status는 'answered' 또는
'abstained'이고, calls는 dict(name, args, result)의 목록이다.

이 명령은 규칙 기반 방식을 채점한다. LLM Agent는 src/agent/live.py가 같은 채점기로 평가한다.
채점은 정해진 조건을 자동으로 확인할 뿐 문장이 옳은지 판단하지 않는다. 답변은 사람이 따로 읽어야 한다.
"""

import argparse, json, re, statistics, time
from pathlib import Path
from src.agent.tools import SCHEMAS, Tools
from src.pipeline import ROOT

QUESTIONS = ROOT / 'eval/m6_questions.json'
UNITS = r'%p|%|건|회|개'


def quantities(text):
    """답변에서 단위가 붙은 수치를 (값, 단위)로 찾는다. 2025년, 3월, 2025-11 같은 날짜는 제외된다."""
    return [
        (float(n.replace(',', '').replace('−', '-')), u)
        for n, u in re.findall(rf'([-+−]?\d[\d,]*(?:\.\d+)?)\s*({UNITS})(?!월)', text)
    ]


def matches(value, unit, target, target_unit, tolerance):
    """단위가 같고 값의 크기가 허용 오차 안이면 참. 부호는 보지 않는다."""
    return unit == target_unit and abs(abs(value) - abs(target)) <= tolerance + 1e-9


def ungrounded(answer):
    """성공한 조회 결과에 없는 수치. 소수 첫째 자리로 반올림한 값은 인정한다."""
    facts = [
        (f['value'], f['unit'])
        for c in answer['calls']
        if c['result'].get('ok')
        for f in c['result']['facts']
    ]
    lists = [
        (w['complaints'], '건')
        for c in answer['calls']
        if c['result'].get('ok')
        for k in ('weeks', 'alerts')
        for w in c['result'].get(k, [])
    ]
    return [
        (v, u)
        for v, u in quantities(answer['text'])
        if not any(
            matches(v, u, f, fu, 0.051 if u.startswith('%') or isinstance(f, float) else 0)
            for f, fu in facts + lists
        )
    ]


def same_arguments(call, expect):
    """limit을 뺀 인자가 정답과 모두 같은가. 조건이 하나라도 더 있으면 대상이 달라지므로 틀린 것으로 본다."""
    if call['name'] != expect['tool'] and not set(expect['args']) <= set(
        SCHEMAS[call['name']]['parameters']['properties']
    ):
        return True  # 정답으로 인정하는 다른 도구라 인자가 다르다
    return {k: v for k, v in call['args'].items() if k != 'limit'} == expect['args']


def direction_ok(text, value):
    """늘어난 값을 줄었다고만 쓰거나 그 반대로 쓰지 않았는가. matches()가 부호를 보지 않아 따로 확인한다."""
    up, down = re.search(r'증가|늘|상승|높아', text), re.search(r'감소|줄|하락|낮아', text)
    return bool(up or not down) if value > 0 else bool(down or not up)


def grade(expect, answer):
    """답변 하나를 조건별로 채점해 {조건: 통과 여부}로 돌려준다."""
    checks = {'status': answer['status'] == expect['status'], 'grounded': not ungrounded(answer)}
    if expect['status'] == 'abstained':
        checks['reason'] = answer.get('reason') in expect['reasons']
        return checks
    good = [c for c in answer['calls'] if c['result'].get('ok')]
    accepted = {expect['tool'], *expect.get('other_tools', [])}
    checks['tool'] = any(c['name'] in accepted for c in good)
    checks['arguments'] = any(c['name'] in accepted and same_arguments(c, expect) for c in good)
    if expect['values']:
        found = [
            any(matches(v, u, e['value'], e['unit'], e['tolerance']) for v, u in quantities(answer['text']))
            for e in expect['values']
        ]
        checks['facts'] = any(found) if expect['any_value'] else all(found)
        if expect['tool'] == 'compare_year':
            checks['direction'] = direction_ok(answer['text'], expect['values'][0]['value'])
    if expect['caveats']:
        checks['caveats'] = set(expect['caveats']) <= set(answer.get('caveats', []))
    return checks


def evaluate(agent, questions):
    """문항을 차례로 묻고 답변, 조건별 결과, 걸린 시간을 기록한다."""
    records = []
    for q in questions:
        began = time.perf_counter()
        try:
            answer = agent(q['question'])
            checks, error = grade(q['expect'], answer), None
        except Exception as failure:
            answer, checks, error = None, {'ran': False}, type(failure).__name__
        records.append(
            dict(
                id=q['id'],
                split=q['split'],
                category=q['category'],
                question=q['question'],
                passed=all(checks.values()),
                failed=[k for k, v in checks.items() if not v],
                checks=checks,
                error=error,
                seconds=round(time.perf_counter() - began, 4),
                answer=answer,
            )
        )
    return records


def summary(records, questions):
    """채점 기록을 [통과 수, 전체 수] 형태의 지표로 모은다."""
    want = {q['id']: q['expect']['status'] for q in questions}
    said = lambda r: r['answer'] and r['answer']['status'] == 'abstained'
    should = [r for r in records if want[r['id']] == 'abstained']
    share = lambda key: (lambda c: [sum(c), len(c)])(
        [r['checks'][key] for r in records if key in r['checks']]
    )
    by = {}
    for r in records:
        p = by.setdefault(r['category'], [0, 0])
        p[0] += r['passed']
        p[1] += 1
    return dict(
        passed=[sum(r['passed'] for r in records), len(records)],
        by_category=by,
        tool=share('tool'),
        arguments=share('arguments'),
        facts=share('facts'),
        caveats=share('caveats'),
        grounded=share('grounded'),
        abstained_when_needed=[sum(bool(said(r)) for r in should), len(should)],
        abstained_needlessly=[
            sum(bool(said(r)) for r in records if r not in should),
            len(records) - len(should),
        ],
        errors=sum(r['error'] is not None for r in records),
        median_seconds=statistics.median(r['seconds'] for r in records),
    )


def load(split='all'):
    """평가 문항 파일과 선택한 묶음의 문항을 읽는다."""
    data = json.loads(QUESTIONS.read_text(encoding='utf-8'))
    return data, [q for q in data['questions'] if split in ('all', q['split'])]


def main():
    from src.agent.baseline import RuleAgent

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--split', choices=['dev', 'test', 'check', 'all'], default='all')
    p.add_argument('--out', default='outputs/m6')
    a = p.parse_args()
    data, questions = load(a.split)
    tools = Tools()
    if tools.snapshot()['source_sha256'] != data['snapshot_sha256']:
        raise SystemExit('이 평가의 정답은 다른 데이터 스냅샷에서 만들었습니다.')
    records = evaluate(RuleAgent(tools), questions)
    result = dict(
        agent='rule_baseline',
        llm=False,
        questions_version=data['version'],
        snapshot_sha256=data['snapshot_sha256'],
        splits={
            s: summary([r for r in records if r['split'] == s], questions)
            for s in ('dev', 'test', 'check')
            if any(r['split'] == s for r in records)
        },
        records=records,
    )
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'rule_baseline.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8'
    )
    for r in records:
        print(
            r['id'],
            'PASS' if r['passed'] else 'FAIL ' + ','.join(r['failed']),
            '|',
            r['question'],
            '->',
            (r['answer'] or {}).get('text', r['error']),
        )
    print(json.dumps(result['splits'], ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
