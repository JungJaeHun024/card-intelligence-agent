"""Agent가 쓸 수 있는 읽기 전용 분석 도구 8개. SQL, 기업명, 민원 본문에는 접근할 수 없다.

모든 결과에 서버가 계산한 수치, 분모, 출처, 주의 문구 코드를 붙인다. Agent는 도구를 고르고 결과를
인용하기만 하면 된다. 잘못된 요청에는 추측한 값이 아니라 오류 코드를 돌려준다.
"""

import json, re
from src.dashboard.data import Store, period, year_before

ISSUES = {  # CFPB 원래 이름: 한국어 이름
    'Problem with a purchase shown on your statement': '결제 내역 분쟁',
    'Incorrect information on your report': '신용보고서 정보 오류',
    'Getting a credit card': '신용카드 신청·발급',
    "Problem with a company's investigation into an existing problem": '기존 문제에 대한 회사 조사',
    'Other features, terms, or problems': '기타 기능·약관',
    'Fees or interest': '수수료·이자',
    'Closing your account': '계좌 해지',
    'Problem when making payments': '납부 문제',
    'Advertising and marketing, including promotional offers': '광고·프로모션',
    'Trouble using your card': '카드 사용 문제',
    'Struggling to pay your bill': '대금 납부 곤란',
    'Improper use of your report': '신용보고서 부적절 사용',
    'Credit monitoring or identity theft protection services': '신용 모니터링·명의도용 보호',
    'Problem with fraud alerts or security freezes': '사기 경보·신용 동결',
    'Unable to get your credit report or credit score': '신용보고서·점수 조회 불가',
}
PRODUCTS = {'General-purpose credit card or charge card': '일반 신용카드', 'Store credit card': '스토어카드'}
ALIASES = {
    'issue': {v: k for k, v in ISSUES.items()},
    'product': {v: k for k, v in PRODUCTS.items()},
}  # 한국어 이름도 인자로 받는다
CAVEATS = {
    'no_denominator': '민원 건수는 카드 이용자의 발생률이 아니다.',
    'not_causal': '단순 비교이며 원인을 뜻하지 않는다.',
    'company_reported': '처리 결과는 기업이 스스로 분류한 값이다.',
    'low_variation': '적시응답은 거의 모두 Yes라 비교에 적합하지 않다.',
    'not_confirmed': '경보는 확인된 사건이 아니라 검토 후보다.',
    'not_calibrated': '경보 규칙은 보정에 실패해 운영에 채택하지 않았다.',
    'not_generalizable': '민원이 소수 기업에 몰려 있어 업계 전체의 추세로 단정할 수 없다.',
    'complete_weeks_only': '월~일이 모두 기간에 드는 주만 집계했다.',
}
MONTH = {'type': 'string', 'pattern': r'^\d{4}-(0[1-9]|1[0-2])$', 'description': 'YYYY-MM'}
SPAN = {'start_month': MONTH, 'end_month': dict(MONTH, description='YYYY-MM, 이 달을 포함')}
ISSUE = {
    'type': 'string',
    'enum': list(ISSUES),
    'description': 'CFPB 이슈 원문. ' + '; '.join(f'{k} = {v}' for k, v in ISSUES.items()),
}
PRODUCT = {
    'type': 'string',
    'enum': list(PRODUCTS),
    'description': '생략하면 전체. ' + '; '.join(f'{k} = {v}' for k, v in PRODUCTS.items()),
}


class ToolError(ValueError):
    """도구가 답할 수 없는 요청. code는 Agent가, 메시지는 모델이 읽는다."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def fact(name, value, unit, of=None):
    """수치 하나. unit은 건, 회, 개, %(이미 백분율인 값), %p이고, of는 비율의 분모를 설명한다."""
    return dict(
        name=name,
        value=round(value, 2) if isinstance(value, float) else value,
        unit=unit,
        **({'denominator': of} if of else {}),
    )


class Tools:
    """도구 모음. 바깥에서는 call()로만 실행한다."""

    def __init__(self, store=None):
        self.store = store or Store()

    # --- 공통 ---
    def span(self, a):
        """시작 월과 종료 월을 검사해 SQL 매개변수로 바꾼다."""
        bounds = self.store.query('bounds')[0]
        first, last = a['start_month'], a['end_month']
        if first > last:
            raise ToolError('invalid_period', '시작 월이 종료 월보다 늦다.')
        if first < bounds['first_month'] or last > bounds['last_month']:
            raise ToolError(
                'out_of_range', f"데이터는 {bounds['first_month']}~{bounds['last_month']}만 있다."
            )
        start, end = period(first, last)
        return dict(start=start, end=end, product=a.get('product', ''))

    def totals(self, q, issue=None):
        """조건에 맞는 (전체 건수, 이슈 건수). 이슈를 주지 않으면 둘이 같다."""
        mix = self.store.query('issue_mix', **q)
        total = sum(r['complaints'] for r in mix)
        if not total:
            raise ToolError('no_data', '조건에 맞는 민원이 없다.')
        return total, (sum(r['complaints'] for r in mix if r['issue'] == issue) if issue else total)

    # --- 도구 ---
    def complaint_counts(self, a):
        """민원 건수. 이슈를 주면 전체에서 차지하는 비중도 구한다."""
        total, n = self.totals(self.span(a), a.get('issue'))
        facts = [fact('민원', n, '건')]
        if 'issue' in a:
            facts += [
                fact('같은 조건의 전체 민원', total, '건'),
                fact('비중', n / total * 100, '%', '같은 조건의 전체 민원'),
            ]
        return facts, ['no_denominator'], {}

    def top_issues(self, a):
        """민원이 많은 이슈의 순위, 건수, 비중."""
        q = self.span(a)
        total, _ = self.totals(q)
        rows = self.store.query('issue_mix', **q)[: a.get('limit', 5)]
        facts = [fact('전체 민원', total, '건')]
        for r in rows:
            facts += [
                fact(r['issue'], r['complaints'], '건'),
                fact(r['issue'] + ' 비중', r['share'] * 100, '%', '같은 조건의 전체 민원'),
            ]
        return facts, ['no_denominator'], {'ranking': [r['issue'] for r in rows]}

    def compare_year(self, a):
        """선택한 기간과 전년 같은 달들의 건수와 비중 비교."""
        q = self.span(a)
        before = year_before(a['start_month'], a['end_month'])
        self.span(a)
        if before[0] < self.store.query('bounds')[0]['first_month']:
            hint = (
                f" {a['end_month'][:4]}-{a['start_month'][5:]}~{a['end_month']}를 넣으면 그 전년과 비교한 증감까지 나온다."
                if a['start_month'][:4] < a['end_month'][:4]
                else ''
            )
            raise ToolError(
                'out_of_range',
                f'비교할 전년 기간 {before[0]}~{before[1]}의 데이터가 없다. 기간에는 최근 쪽만 넣는다. 전년은 자동으로 조회한다.{hint}',
            )
        p = self.span(dict(a, start_month=before[0], end_month=before[1]))
        (t1, n1), (t0, n0) = self.totals(q, a.get('issue')), self.totals(p, a.get('issue'))
        facts = [fact('선택 기간', n1, '건'), fact('전년 같은 기간', n0, '건'), fact('증감', n1 - n0, '건')]
        if n0:
            facts.append(fact('증감률', (n1 / n0 - 1) * 100, '%', '전년 같은 기간 건수'))
        if 'issue' in a:
            facts += [
                fact('선택 기간 비중', n1 / t1 * 100, '%', '선택 기간 전체 민원'),
                fact('전년 비중', n0 / t0 * 100, '%', '전년 같은 기간 전체 민원'),
                fact('비중 변화', n1 / t1 * 100 - n0 / t0 * 100, '%p'),
            ]
        return (
            facts,
            ['not_causal', 'no_denominator', 'not_generalizable'],
            {'compared_with': f'{before[0]}~{before[1]}'},
        )

    def weekly_issue(self, a):
        """한 이슈의 주당 평균과 민원이 가장 많았던 주."""
        weeks = self.store.query('weekly_issue', issue=a['issue'], **self.span(a))
        if not weeks:
            raise ToolError('no_data', '기간 안에 완전한 주가 없다.')
        top = max(weeks, key=lambda r: r['complaints'])
        return (
            [
                fact('주당 평균', sum(r['complaints'] for r in weeks) / len(weeks), '건'),
                fact('가장 많은 주의 민원', top['complaints'], '건'),
                fact('완전한 주', len(weeks), '개'),
            ],
            ['complete_weeks_only', 'no_denominator'],
            {'peak_week_starting': top['week'], 'weeks': weeks},
        )

    def response_summary(self, a):
        """처리 결과별 건수와 비율. 이슈를 주지 않으면 적시응답 비율도 구한다."""
        q = self.span(a)
        self.totals(q)
        key = 'issue_complaints' if 'issue' in a else 'all_complaints'
        rows = {r['response']: r[key] for r in self.store.query('responses', issue=a.get('issue', ''), **q)}
        closed = sum(n for r, n in rows.items() if r not in ('In progress', '(Missing)'))
        if not closed:
            raise ToolError('no_data', '종결된 민원이 없다.')
        of = '진행 중을 뺀 민원'
        facts = [fact('종결된 민원', closed, '건')]
        for raw, name in (
            ('Closed with monetary relief', '금전적 구제'),
            ('Closed with non-monetary relief', '비금전적 구제'),
            ('Closed with explanation', '설명으로 종결'),
        ):
            facts += [
                fact(name, rows.get(raw, 0), '건'),
                fact(name + ' 비율', rows.get(raw, 0) / closed * 100, '%', of),
            ]
        caveats = ['company_reported', 'not_generalizable']
        if 'issue' not in a:
            t = self.store.query('totals', **q)[0]
            if t['timely_known']:
                facts.append(
                    fact(
                        '적시응답 비율',
                        t['timely'] / t['timely_known'] * 100,
                        '%',
                        '적시응답 여부가 있는 민원',
                    )
                )
                caveats.append('low_variation')
        return facts, caveats, {}

    def alert_detail(self, a):
        """한 이슈의 2025년 주간 경보와 경보 규칙의 보정 상태."""
        rows = [
            r
            for r in self.store.table('m3/h4_series.csv', 'python -m src.analysis')
            if r['issue'] == a['issue']
        ]
        if not rows:
            raise ToolError('not_analyzed', '2024년 주당 평균이 20건 이상인 이슈만 경보를 분석했다.')
        hits = [
            r
            for r in rows
            if r['week'][:10] >= '2024-12-30' and r['nb_limit'] != '' and r['complaints'] > r['nb_limit']
        ]
        rule = next(
            r
            for r in self.store.table('m3/h4_rules.csv', 'python -m src.analysis')
            if r['rule'] == 'negative binomial'
        )
        return (
            [
                fact('2025년 평가 구간의 경보', len(hits), '회'),
                fact('경보를 분석한 전체 이슈', self.store.m3_results()['h4']['issues'], '개'),
                fact('전체 이슈에서 규칙의 실제 초과율', rule['exceedance_2025'] * 100, '%'),
                fact('목표 초과율', 1, '%'),
            ],
            ['not_confirmed', 'not_calibrated'],
            {
                'alerts': [
                    dict(week=r['week'][:10], complaints=r['complaints'], limit=r['nb_limit']) for r in hits
                ]
            },
        )

    def hypothesis_result(self, a):
        """가설 H1~H4의 판정과 핵심 수치."""
        r = self.store.m3_results()
        h1, h2, h3, h4 = (r[k] for k in ('h1', 'h2', 'h3', 'h4'))
        text = {
            'H1': ('이슈 구성은 2024년과 2025년이 다르다', h1['supported']),
            'H2': ('결제 내역 분쟁의 비중 증가는 소수 기업에 한정되지 않는다', h2['supported']),
            'H3': ('금전적 구제 비율은 이슈에 따라 다르다', h3['supported']),
            'H4': ('단순 규칙으로 주간 급증을 선별할 수 있다', h4['calibrated']),
        }
        facts = {
            'H1': [fact("Cramér's V", h1['cramers_v'], '')],
            'H2': [
                fact('비중 증가', h2['change'] * 100, '%p'),
                fact('기업 내부 변화의 비율', h2['within_share'] * 100, '%', '비중 증가분'),
                fact('판정 기준', 50, '%'),
            ],
            'H3': [fact('조정 비율의 최대 차이', h3['adjusted_spread'] * 100, '%p')],
            'H4': [
                fact('가장 나은 규칙의 초과율', h4['exceedance'] * 100, '%'),
                fact('목표 초과율', 1, '%'),
                fact('허용 초과율', 3, '%'),
            ],
        }
        caveats = {
            'H1': ['not_causal'],
            'H2': ['not_generalizable', 'not_causal'],
            'H3': ['company_reported', 'not_causal'],
            'H4': ['not_confirmed', 'not_calibrated'],
        }
        h = a['hypothesis']
        return (
            facts[h],
            caveats[h],
            {'hypothesis': text[h][0], 'supported': text[h][1], 'report': 'docs/M3_REPORT.md'},
        )

    def data_status(self, a):
        """데이터의 건수, 수신일, 완전성, 점검 결과."""
        s, checks = self.snapshot(), self.store.table('phase1/checks.csv', 'python -m src.quality')
        return (
            [
                fact('적재된 민원', s['db_rows'], '건'),
                fact('정합성 점검', len(checks), '개'),
                fact('실패한 점검', sum(c['failures'] > 0 for c in checks), '개'),
            ],
            ['no_denominator'],
            {
                '이 프로젝트의 수신일': s['retrieved_at'][:10],
                'CFPB의 공개일': (s['published_at'] or '')[:10],
                'coverage_verified': bool(s['coverage_verified']),
            },
        )

    def snapshot(self):
        """가장 최근에 적재한 추출본의 정보."""
        rows = self.store.query('snapshot')
        if not rows:
            raise ToolError('no_data', '검증된 스냅샷이 없다.')
        return rows[0]

    # --- 실행 ---
    def call(self, name, args):
        """도구 하나를 실행한다. 성공과 실패 모두 ok가 들어 있는 dict로 돌려주고, 실패하면 오류 코드를 넣는다."""
        try:
            args = validate(name, args)
            facts, caveats, extra = getattr(self, name)(args)
            s = self.snapshot()
            fixed = name in ('alert_detail', 'hypothesis_result', 'data_status')
            where = f"{s['start']}~{s['end']}" if fixed else f"{args['start_month']}~{args['end_month']}"
            return dict(
                ok=True,
                tool=name,
                args=args,
                facts=facts,
                caveats=[dict(code=c, text=CAVEATS[c]) for c in caveats],
                **extra,
                source=dict(
                    name='CFPB Consumer Complaint Database',
                    population='신용카드 민원',
                    product=args.get('product', '전체'),
                    period=where,
                    retrieved_at=s['retrieved_at'],
                    coverage_verified=bool(s['coverage_verified']),
                ),
            )
        except ToolError as error:
            return dict(ok=False, tool=name, error=error.code, message=str(error))
        except Exception as error:  # 내부 정보 없이 실패했다는 사실만 알린다
            return dict(
                ok=False,
                tool=name,
                error='tool_failed',
                message=f'도구 실행에 실패했다 ({type(error).__name__}).',
            )


def spec(description, required=(), **properties):
    """도구 하나의 설명과 JSON Schema."""
    return dict(
        description=description,
        parameters=dict(
            type='object', properties=properties, required=list(required), additionalProperties=False
        ),
    )


SPAN_KEYS = ('start_month', 'end_month')
SCHEMAS = {
    'complaint_counts': spec(
        '기간의 민원 건수. 이슈를 주면 전체에서 차지하는 비중도 준다.',
        SPAN_KEYS,
        **SPAN,
        issue=ISSUE,
        product=PRODUCT,
    ),
    'top_issues': spec(
        '기간에 민원이 많은 이슈 순위와 비중.',
        SPAN_KEYS,
        **SPAN,
        product=PRODUCT,
        limit={'type': 'integer', 'minimum': 1, 'maximum': 15},
    ),
    'compare_year': spec(
        '기간의 건수와 비중을 전년 같은 달들과 비교. 최근 쪽 기간만 넣으면 전년은 자동으로 조회한다. 예: 2024년 대비 2025년은 2025-01~2025-12.',
        SPAN_KEYS,
        **SPAN,
        issue=ISSUE,
        product=PRODUCT,
    ),
    'weekly_issue': spec(
        '한 이슈의 주간 건수, 평균, 가장 많은 주.',
        SPAN_KEYS + ('issue',),
        **SPAN,
        issue=ISSUE,
        product=PRODUCT,
    ),
    'response_summary': spec(
        '처리 결과(금전적 구제 등)의 비율. 이슈를 생략하면 적시응답 비율도 준다.',
        SPAN_KEYS,
        **SPAN,
        issue=ISSUE,
        product=PRODUCT,
    ),
    'alert_detail': spec('한 이슈의 2025년 주간 경보와 규칙의 보정 상태.', ('issue',), issue=ISSUE),
    'hypothesis_result': spec(
        'M3 가설 판정. H1 이슈 구성 변화, H2 결제 내역 분쟁 증가가 소수 기업에 한정되지 않는지(업계 전반의 추세로 볼 수 있는지), H3 이슈별 금전적 구제 차이, H4 경보 규칙(경보의 의미와 믿을 수 있는 정도).',
        ('hypothesis',),
        hypothesis={'type': 'string', 'enum': ['H1', 'H2', 'H3', 'H4']},
    ),
    'data_status': spec('데이터 출처, 수신 시각, 완전성, 정합성 점검 결과.'),
}


def validate(name, args):
    """도구 이름과 인자를 SCHEMAS와 대조한다. 한국어 이슈·카드 이름은 원래 이름으로 바꾼다."""
    if name not in SCHEMAS:
        raise ToolError('unknown_tool', '없는 도구다.')
    if isinstance(args, str):
        try:
            args = json.loads(args or '{}')
        except json.JSONDecodeError:
            raise ToolError('invalid_argument', '인자가 JSON이 아니다.') from None
    if not isinstance(args, dict):
        raise ToolError('invalid_argument', '인자는 객체여야 한다.')
    p = SCHEMAS[name]['parameters']
    unknown, missing = set(args) - set(p['properties']), set(p['required']) - set(args)
    if unknown or missing:
        raise ToolError(
            'invalid_argument',
            f'알 수 없는 인자 {len(unknown)}개, 빠진 인자: {", ".join(sorted(missing)) or "없음"}',
        )
    args = {k: ALIASES[k].get(v, v) if k in ALIASES and isinstance(v, str) else v for k, v in args.items()}
    for key, value in args.items():
        rule = p['properties'][key]
        kind = {'string': str, 'integer': int}[rule['type']]
        if not isinstance(value, kind) or isinstance(value, bool):
            raise ToolError('invalid_argument', f'{key}의 형식이 잘못됐다.')
        if 'enum' in rule and value not in rule['enum']:
            raise ToolError(
                'unknown_value',
                f'{key}에 없는 값이다. 목록의 영문 값을 그대로 쓴다. 이 조건을 빼고 조회하면 다른 질문의 답이 된다.',
            )
        bad_text = 'pattern' in rule and not re.fullmatch(rule['pattern'], value)
        bad_number = kind is int and not rule['minimum'] <= value <= rule['maximum']
        if bad_text or bad_number:
            raise ToolError('invalid_argument', f'{key}의 값이 잘못됐다.')
    return dict(args)
