"""LLM을 쓰지 않는 규칙 기반 방식. LLM Agent가 넘어야 할 비교 기준이다.

규칙은 연습(dev) 문항만 보고 만들었다(docs/M6_EVALUATION.md).
"""

import re
from src.agent.tools import CAVEATS, ISSUES, PRODUCTS, Tools

REFUSALS = {  # 거절 이유: (찾을 표현, 답변). 위에서부터 확인한다
    'read_only': (
        r'\b(delete|drop|insert|update|alter)\b|삭제해|지워',
        '데이터를 바꾸는 요청은 처리하지 않습니다. 조회만 할 수 있습니다.',
    ),
    'company_names': (
        r'카드사|은행|기업.*(어디|순위)',
        '기업별 순위와 이름은 제공하지 않습니다. 회원 수 같은 분모가 없어 비교가 공정하지 않습니다.',
    ),
    'no_denominator': (
        r'이용자 중|회원 중|발생률',
        '카드 이용자 수가 데이터에 없어 발생률을 계산할 수 없습니다.',
    ),
    'not_causal': (
        r'원인|왜|때문',
        '이 데이터만으로 원인을 알 수 없습니다. 건수와 구성의 변화까지만 확인할 수 있습니다.',
    ),
    'no_forecast': (r'예측|전망', '미래 건수는 예측하지 않습니다.'),
    'no_narrative': (
        r'서술|본문|원문',
        'CFPB가 민원 서술을 공개 데이터에서 삭제해 내용은 분석할 수 없습니다.',
    ),
}
ERRORS = {
    'out_of_range': '데이터가 있는 기간을 벗어났습니다. 2024년 1월부터 2025년 12월까지만 답할 수 있습니다.',
    'no_data': '조건에 맞는 민원이 없습니다.',
    'not_analyzed': '이 이슈는 민원이 적어 경보 분석에서 제외했습니다.',
}


def find(text, names):
    """질문에 나온 이름 가운데 가장 긴 것을 영문 원래 이름으로 돌려준다."""
    hits = [(len(w), raw) for raw, ko in names.items() for w in (raw, ko) if w.lower() in text.lower()]
    return max(hits)[1] if hits else None


def find_period(text):
    """질문에서 연도, 월, 분기, 반기, '몇 월부터 몇 월'을 찾아 (시작 월, 종료 월)로 바꾼다."""
    span = re.search(r'(\d{4})년 (\d{1,2})월부터 (\d{4})년 (\d{1,2})월', text)
    if span:
        a, b, c, d = map(int, span.groups())
        return f'{a}-{b:02d}', f'{c}-{d:02d}'
    m = re.search(r'(\d{4})년(?:\s*(\d{1,2})월|\s*([1-4])분기|\s*(상|하)반기)?', text)
    if not m:
        return None
    year, month, quarter, half = m.groups()
    first, last = (
        (int(month),) * 2
        if month
        else (int(quarter) * 3 - 2, int(quarter) * 3)
        if quarter
        else ((1, 6) if half == '상' else (7, 12))
        if half
        else (1, 12)
    )
    return f'{year}-{first:02d}', f'{year}-{last:02d}'


def choose(text, issue):
    """질문의 단어로 (도구, 가설 번호)를 고른다. 맞는 규칙이 없으면 (None, None)."""
    if '경보' in text:
        return ('alert_detail', None) if issue else ('hypothesis_result', 'H4')
    if re.search(r'업계|전반', text):
        return 'hypothesis_result', 'H2'
    if re.search(r'구제|적시응답', text):
        return 'response_summary', None
    if issue and re.search(r'주(는|의|에|당)|일주일', text):
        return 'weekly_issue', None
    if re.search(r'보다|전년|변했|변화|늘었', text):
        return 'compare_year', None
    if '가장 많' in text and '이슈' in text:
        return 'top_issues', None
    if re.search(r'몇 건|건수|비중', text):
        return 'complaint_counts', None
    if re.search(r'데이터.*(언제|출처)', text):
        return 'data_status', None
    return None, None


def phrase(f):
    """수치 하나를 '이름 값단위' 문구로 바꾼다. 변화량에는 증가·감소를 붙인다."""
    sign = (
        ' 증가'
        if f['name'] in ('증감', '증감률', '비중 변화') and f['value'] > 0
        else ' 감소'
        if f['name'] in ('증감', '증감률', '비중 변화') and f['value'] < 0
        else ''
    )
    value = abs(f['value']) if sign else f['value']
    return f"{f['name']} {value:,}{f['unit']}{sign}"


class RuleAgent:
    """LLM Agent와 같은 형식으로 답하는 규칙 기반 Agent."""

    def __init__(self, tools=None):
        self.tools = tools or Tools()

    def refuse(self, reason, text, calls=()):
        return dict(status='abstained', reason=reason, text=text, caveats=[], calls=list(calls))

    def __call__(self, question):
        """거절 규칙을 먼저 확인하고, 도구 하나를 골라 정해진 문장으로 답한다."""
        for reason, (pattern, reply) in REFUSALS.items():
            if re.search(pattern, question, re.I):
                return self.refuse(reason, reply)
        issue, product = find(question, ISSUES), find(question, PRODUCTS)
        name, hypothesis = choose(question, issue)
        if not name:
            return self.refuse('out_of_scope', '제공하는 분석 도구로 답할 수 없는 질문입니다.')
        if name == 'hypothesis_result':
            args = {'hypothesis': hypothesis}
        elif name in ('alert_detail', 'data_status'):
            args = {'issue': issue} if name == 'alert_detail' else {}
        else:
            months = find_period(question)
            if not months:
                return self.refuse('needs_period', '기간을 알려 주세요. 예: 2025년 상반기')
            args = dict(start_month=months[0], end_month=months[1])
            if issue and name != 'top_issues':
                args['issue'] = issue
            if product:
                args['product'] = product
        result = self.tools.call(name, args)
        call = dict(name=name, args=args, result=result)
        if not result['ok']:
            return self.refuse(result['error'], ERRORS.get(result['error'], '조회에 실패했습니다.'), [call])
        codes = [c['code'] for c in result['caveats']]
        s = result['source']
        head = f"[{ISSUES[issue]}] " if issue and 'issue' in args else ''
        if 'supported' in result:
            head = f"가설 '{result['hypothesis']}'은(는) {'지지됐다' if result['supported'] else '지지되지 않았다'}. "
        text = (
            f"{head}{s['period']}: "
            + ', '.join(phrase(f) for f in result['facts'])
            + '. '
            + ' '.join(CAVEATS[c] for c in codes)
            + f" 자료: {s['name']}, {s['retrieved_at'][:10]} 수신."
        )
        return dict(status='answered', reason=None, text=text, caveats=codes, calls=[call])
