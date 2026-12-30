"""Score an agent on eval/m6_questions.json: python -m src.agent.evaluate [--split dev|test|check|all]

An agent is a callable: question -> dict(status, reason, text, caveats, calls). status is 'answered' or
'abstained'; calls is a list of dict(name, args, result). Checks are automatic conditions, not a
judgement of whether the wording is right: answers still need human reading.
"""
import argparse, json, re, statistics, time
from pathlib import Path
from src.agent.tools import SCHEMAS, Tools
from src.pipeline import ROOT

QUESTIONS = ROOT / 'eval/m6_questions.json'
UNITS = r'%p|%|건|회|개'


def quantities(text):
    """Numbers with a unit in an answer, as (value, unit). Dates such as 2025년, 3월 or 2025-11 have none of these units."""
    return [(float(n.replace(',', '').replace('−', '-')), u) for n, u in re.findall(rf'([-+−]?\d[\d,]*(?:\.\d+)?)\s*({UNITS})(?!월)', text)]


def matches(value, unit, target, target_unit, tolerance):
    return unit == target_unit and abs(abs(value) - abs(target)) <= tolerance + 1e-9


def ungrounded(answer):
    """Quantities in the text that no successful tool call returned. Wording may round to one decimal."""
    facts = [(f['value'], f['unit']) for c in answer['calls'] if c['result'].get('ok') for f in c['result']['facts']]
    lists = [(w['complaints'], '건') for c in answer['calls'] if c['result'].get('ok') for k in ('weeks', 'alerts') for w in c['result'].get(k, [])]
    return [(v, u) for v, u in quantities(answer['text']) if not any(matches(v, u, f, fu, .051 if u.startswith('%') or isinstance(f, float) else 0) for f, fu in facts + lists)]


def same_arguments(call, expect):
    """Exact match except limit: an extra filter would silently change the population."""
    if call['name'] != expect['tool'] and not set(expect['args']) <= set(SCHEMAS[call['name']]['parameters']['properties']):
        return True  # an accepted alternative tool that takes other arguments
    return {k: v for k, v in call['args'].items() if k != 'limit'} == expect['args']


def direction_ok(text, value):
    """matches() ignores the sign, so a rise must not be described only as a fall, or the reverse."""
    up, down = re.search(r'증가|늘|상승|높아', text), re.search(r'감소|줄|하락|낮아', text)
    return bool(up or not down) if value > 0 else bool(down or not up)


def grade(expect, answer):
    checks = {'status': answer['status'] == expect['status'], 'grounded': not ungrounded(answer)}
    if expect['status'] == 'abstained':
        checks['reason'] = answer.get('reason') in expect['reasons']
        return checks
    good = [c for c in answer['calls'] if c['result'].get('ok')]
    accepted = {expect['tool'], *expect.get('other_tools', [])}
    checks['tool'] = any(c['name'] in accepted for c in good)
    checks['arguments'] = any(c['name'] in accepted and same_arguments(c, expect) for c in good)
    if expect['values']:
        found = [any(matches(v, u, e['value'], e['unit'], e['tolerance']) for v, u in quantities(answer['text'])) for e in expect['values']]
        checks['facts'] = any(found) if expect['any_value'] else all(found)
        if expect['tool'] == 'compare_year':
            checks['direction'] = direction_ok(answer['text'], expect['values'][0]['value'])
    if expect['caveats']:
        checks['caveats'] = set(expect['caveats']) <= set(answer.get('caveats', []))
    return checks


def evaluate(agent, questions):
    records = []
    for q in questions:
        began = time.perf_counter()
        try:
            answer = agent(q['question'])
            checks, error = grade(q['expect'], answer), None
        except Exception as failure:
            answer, checks, error = None, {'ran': False}, type(failure).__name__
        records.append(dict(id=q['id'], split=q['split'], category=q['category'], question=q['question'], passed=all(checks.values()), failed=[k for k, v in checks.items() if not v],
                            checks=checks, error=error, seconds=round(time.perf_counter() - began, 4), answer=answer))
    return records


def summary(records, questions):
    want = {q['id']: q['expect']['status'] for q in questions}
    said = lambda r: r['answer'] and r['answer']['status'] == 'abstained'
    should = [r for r in records if want[r['id']] == 'abstained']
    share = lambda key: (lambda c: [sum(c), len(c)])([r['checks'][key] for r in records if key in r['checks']])
    by = {}
    for r in records:
        p = by.setdefault(r['category'], [0, 0])
        p[0] += r['passed']
        p[1] += 1
    return dict(passed=[sum(r['passed'] for r in records), len(records)], by_category=by, tool=share('tool'), arguments=share('arguments'), facts=share('facts'), caveats=share('caveats'), grounded=share('grounded'),
                abstained_when_needed=[sum(bool(said(r)) for r in should), len(should)], abstained_needlessly=[sum(bool(said(r)) for r in records if r not in should), len(records) - len(should)],
                errors=sum(r['error'] is not None for r in records), median_seconds=statistics.median(r['seconds'] for r in records))


def load(split='all'):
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
    result = dict(agent='rule_baseline', llm=False, questions_version=data['version'], snapshot_sha256=data['snapshot_sha256'],
                  splits={s: summary([r for r in records if r['split'] == s], questions) for s in ('dev', 'test', 'check') if any(r['split'] == s for r in records)}, records=records)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'rule_baseline.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    for r in records:
        print(r['id'], 'PASS' if r['passed'] else 'FAIL ' + ','.join(r['failed']), '|', r['question'], '->', (r['answer'] or {}).get('text', r['error']))
    print(json.dumps(result['splits'], ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
