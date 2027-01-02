"""실제 CFPB 민원 분석 화면. 로컬에서만 실행한다: python -m src.dashboard.app"""

import argparse, logging, textwrap
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, dcc, html, no_update
from src.agent.llm import MAX_QUESTION, REASONS, ProviderError
from src.dashboard.data import DataMissing, Store, period, year_before

BLUE, ORANGE, QUIET, INK, MUTED, GRID = '#257de0', '#f47230', '#a8a8a8', '#191919', '#5f6670', '#e6e8ec'
PAGES = [
    ('/', '개요'),
    ('/issues', '이슈 탐색'),
    ('/statistics', '통계분석'),
    ('/quality', '데이터 품질'),
    ('/ask', 'AI와 대화'),
    ('/ai', 'AI 평가'),
]
FILTERS = {'/': {'period', 'product'}, '/issues': {'period', 'product', 'issue'}, '/statistics': {'issue'}}
CHECK_NAMES = {
    'duplicate complaint IDs': '민원 ID 중복',
    'non-numeric complaint IDs': '숫자가 아닌 민원 ID',
    'invalid received date': '잘못된 접수일',
    'invalid sent date': '잘못된 기업 전달일',
    'sent before received': '접수보다 빠른 전달',
    'timely outside Yes/No/missing': '정의되지 않은 적시응답 값',
    'literal None or N/A text': '결측을 뜻하는 문자열',
    'untrimmed issue or company': '앞뒤 공백이 있는 이슈·기업',
    'calendar days without data': '데이터가 없는 날짜',
    'raw rows missing or different in complaints': '원천과 다르거나 빠진 DB 행',
    'complaints rows not in raw': '원천에 없는 DB 행',
    'monthly_issue view total differs from table': '월별 집계 합계 불일치',
}


# --- 화면을 이루는 부품 ---


def count(x):
    """건수를 천 단위 쉼표로 쓴다."""
    return f'{x:,.0f}'


def pct(x, digits=1):
    """비율을 %로 쓴다. 값이 없으면 –."""
    return '–' if x is None else f'{x * 100:.{digits}f}%'


def points(x):
    """비율의 차이를 부호가 있는 %p로 쓴다."""
    return '–' if x is None else f'{x * 100:+.1f}%p'


def ratio(a, b):
    """a / b. 분모가 0이거나 없으면 None."""
    return a / b if b else None


def table(rows, columns):
    """columns는 (열 이름, 제목, 숫자 형식 함수)의 목록이다. 글자 열은 형식 함수에 None을 넣는다."""
    return html.Div(
        html.Table(
            [
                html.Thead(
                    html.Tr([html.Th(h, className='num' if f else '', scope='col') for _, h, f in columns])
                ),
                html.Tbody(
                    [
                        html.Tr(
                            [
                                html.Td(f(r[k]) if f else r[k], className='num' if f else '')
                                for k, _, f in columns
                            ]
                        )
                        for r in rows
                    ]
                ),
            ]
        ),
        className='scroll',
    )


def figure(height, **layout):
    """공통 모양을 적용한 빈 Plotly 그래프."""
    fig = go.Figure()
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=16, t=8, b=8),
        paper_bgcolor='white',
        plot_bgcolor='white',
        showlegend=False,
        font=dict(family='Malgun Gothic, Segoe UI, sans-serif', size=13, color=INK),
        hoverlabel=dict(bgcolor='white', font_color=INK, bordercolor=GRID),
        legend=dict(orientation='h', y=1.02, yanchor='bottom', x=0),
        bargap=0.35,
        dragmode=False,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, automargin=True, tickfont_color=MUTED)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, automargin=True, ticksuffix=' ')
    fig.update_xaxes(title_font_size=13)
    fig.update_layout(**layout)
    return fig


def card(title, *body, source, note=None):
    """제목, 설명, 본문, 자료 출처로 이루어진 화면 단위."""
    return html.Section(
        [
            html.H2(title),
            html.P(note, className='note') if note else None,
            *body,
            html.P(source, className='source'),
        ],
        className='card',
    )


def chart(fig, name, rows, columns, wide=False):
    """그래프와 같은 내용의 표를 함께 만든다. wide는 이름이 길어 좁은 화면에서 옆으로 밀어 보는 그래프다."""
    return [
        html.Div(
            dcc.Graph(
                figure=fig,
                config=dict(displayModeBar=False, responsive=True),
                style={'height': f'{fig.layout.height}px'},
            ),
            role='img',
            className='wide-chart' if wide else '',
            style={'minHeight': f'{fig.layout.height}px'},
            **{'aria-label': name},
        ),
        html.Details([html.Summary('표로 보기'), table(rows, columns)]),
    ]


def tile(label, value, sub=''):
    """핵심 수치 하나를 보여 주는 칸."""
    return html.Div(
        [
            html.Div(label, className='label'),
            html.Div(value, className='value'),
            html.Div(sub, className='sub'),
        ],
        className='tile',
    )


def message(title, text, error=False):
    """데이터가 없거나 오류가 났을 때의 안내."""
    return html.Div(
        [html.H2(title), html.P(text, className='lead')],
        className='message' + (' error' if error else ''),
        role='alert' if error else 'status',
    )


def heading(title, lead):
    """화면 제목과 한 줄 설명."""
    return html.Header([html.H1(title), html.P(lead, className='lead')])


def bars(rows, key, value, height=None, fmt=pct, hover='%{y}<br>%{text}<extra></extra>'):
    """가로 막대그래프. 첫 행이 맨 위에 온다."""
    rows = rows[::-1]
    fig = figure(height or 40 + 30 * len(rows))
    fig.add_bar(
        y=[r[key] for r in rows],
        x=[r[value] for r in rows],
        orientation='h',
        marker=dict(color=BLUE, cornerradius=4),
        text=[fmt(r[value]) for r in rows],
        textposition='outside',
        cliponaxis=False,
        hovertemplate=hover,
    )
    fig.update_yaxes(showgrid=False)
    fig.update_xaxes(visible=False, range=[0, max(r[value] for r in rows) * 1.15 or 1])
    return fig


# --- 화면 ---


def source_line(snapshot, first, last, product):
    """수치마다 붙이는 자료 출처: 모집단, 기간, 수신일, 완전성."""
    verified = 'CFPB 건수와 일치' if snapshot['coverage_verified'] else '완전성 미확인'
    return f"자료: CFPB Consumer Complaint Database · 신용카드 민원({product or '전체 카드 종류'}) · 접수 {first}~{last} · {snapshot['retrieved_at'][:10]} 수신 · {verified}"


def selection(store, first, last, product):
    """화면의 필터를 SQL 매개변수로 바꾼다."""
    start, end = period(first, last)
    return dict(start=start, end=end, product=product or '')


def snapshot_of(store):
    """가장 최근에 적재한 추출본의 정보."""
    rows = store.query('snapshot')
    if not rows:
        raise DataMissing('검증된 스냅샷이 없습니다. src.pipeline import-snapshot으로 적재하세요.')
    return rows[0]


def overview(store, first, last, product, issue):
    """개요: 민원 건수, 월별 추이, 이슈별 비중, 전년 비교."""
    q, snap, bounds = selection(store, first, last, product), snapshot_of(store), store.query('bounds')[0]
    head = heading('민원 개요', '무엇이 얼마나 접수됐고, 전년 같은 기간과 무엇이 달라졌는지 봅니다.')
    now = store.query('totals', **q)[0]
    if not now['complaints']:
        return [head, message('해당하는 민원이 없습니다', '기간이나 카드 종류를 바꿔 보세요.')]
    before_months = year_before(first, last)
    comparable = before_months[0] >= bounds['first_month']
    p = selection(store, *before_months, product)
    before = store.query('totals', **p)[0] if comparable else None
    if before and not before['complaints']:
        before = None
    against = f'전년 동기 {before_months[0]}~{before_months[1]}' if before else '전년 동기 데이터 없음'
    monthly = store.query('monthly', **q)
    mix = store.query('issue_mix', **q)
    old = {r['issue']: r for r in store.query('issue_mix', **p)} if before else {}
    for r in mix:
        r['before'] = old.get(r['issue'], {}).get('complaints', 0) if before else None
        r['change'] = r['share'] - old.get(r['issue'], {}).get('share', 0) if before else None
    relief, timely = ratio(now['relief'], now['closed']), ratio(now['timely'], now['timely_known'])
    src = source_line(snap, first, last, product)
    volume = figure(280, hovermode='x')
    volume.add_bar(
        x=[r['month'] for r in monthly],
        y=[r['complaints'] for r in monthly],
        marker=dict(color=BLUE, cornerradius=4),
        hovertemplate='%{x}<br>%{y:,}건<extra></extra>',
    )
    volume.update_xaxes(type='category', showgrid=False, nticks=12)
    volume.update_yaxes(tickformat=',', tickfont_color=MUTED)
    parts = [
        html.Div(
            [
                tile(
                    '민원',
                    f"{count(now['complaints'])}건",
                    f"{now['complaints'] / before['complaints'] - 1:+.1%} · {against}" if before else against,
                ),
                tile('가장 많은 이슈의 비중', pct(mix[0]['share']), mix[0]['issue']),
                tile(
                    '금전적 구제로 종결',
                    pct(relief),
                    f"{points(relief - ratio(before['relief'], before['closed']))} · 전년 동기 대비"
                    if before and before['closed'] and relief is not None
                    else f"종결 {count(now['closed'])}건 기준",
                ),
                tile('적시응답', pct(timely, 2), f"응답 여부가 있는 {count(now['timely_known'])}건 기준"),
            ],
            className='tiles',
        ),
        card(
            '월별 민원',
            *chart(
                volume,
                '월별 민원 건수 막대그래프',
                monthly,
                [('month', '월', None), ('complaints', '민원', count)],
            ),
            source=src,
            note='월마다 날짜 수가 다릅니다. 건수는 카드 이용자의 민원 발생률이 아닙니다.',
        ),
        card(
            '이슈별 비중',
            *chart(
                bars(mix, 'issue', 'share'),
                '이슈별 비중 가로 막대그래프',
                mix,
                [('issue', '이슈', None), ('complaints', '민원', count), ('share', '비중', pct)],
                wide=True,
            ),
            source=src,
            note='분모는 선택한 조건의 전체 민원입니다.',
        ),
    ]
    if before:
        changed = sorted(mix, key=lambda r: -abs(r['change']))
        parts.append(
            card(
                '전년 같은 기간과 비교',
                table(
                    changed,
                    [
                        ('issue', '이슈', None),
                        ('before', '전년', count),
                        ('complaints', '선택 기간', count),
                        ('share', '비중', pct),
                        ('change', '비중 변화', points),
                    ],
                ),
                source=src + f' · 비교 {before_months[0]}~{before_months[1]}',
                note='단순 비교입니다. 기업 쏠림을 반영한 판정은 통계분석 화면에 있습니다.',
            )
        )
    return [head, *parts]


def explorer(store, first, last, product, issue):
    """이슈 탐색: 이슈 하나의 주간 추이, 하위 이슈, 처리 결과."""
    q, snap = dict(selection(store, first, last, product), issue=issue), snapshot_of(store)
    head = heading('이슈 탐색', issue)
    sub = store.query('sub_issues', **q)
    if not sub:
        return [head, message('해당하는 민원이 없습니다', '기간, 카드 종류 또는 이슈를 바꿔 보세요.')]
    n, total = (
        sum(r['complaints'] for r in sub),
        store.query('totals', start=q['start'], end=q['end'], product=q['product'])[0]['complaints'],
    )
    weekly, responses = store.query('weekly_issue', **q), store.query('responses', **q)
    src = source_line(snap, first, last, product)
    relief = next((r for r in responses if r['response'] == 'Closed with monetary relief'), None)
    parts = [
        html.Div(
            [
                tile('민원', f'{count(n)}건', f'전체 {count(total)}건 중 {pct(n / total)}'),
                tile(
                    '주당 평균',
                    f"{sum(r['complaints'] for r in weekly) / len(weekly):,.1f}건" if weekly else '–',
                    f'완전한 {len(weekly)}주 기준',
                ),
                tile(
                    '금전적 구제 비율',
                    pct(relief['issue_share'] if relief else 0),
                    f"전체 이슈 {pct(relief['all_share'] if relief else 0)}",
                ),
            ],
            className='tiles',
        )
    ]
    if weekly:
        trend = figure(300, hovermode='x unified')
        trend.add_scatter(
            x=[r['week'] for r in weekly],
            y=[r['complaints'] for r in weekly],
            mode='lines' if len(weekly) > 1 else 'markers',
            line=dict(color=BLUE, width=2),
            hovertemplate='%{y:,}건<extra></extra>',
        )
        trend.update_xaxes(
            type='date', showgrid=False, hoverformat='%Y-%m-%d 주', tickformat='%Y-%m', nticks=8
        )
        trend.update_yaxes(rangemode='tozero', tickformat=',', tickfont_color=MUTED)
        parts.append(
            card(
                '주간 추이',
                *chart(
                    trend,
                    '주간 민원 건수 선그래프',
                    weekly,
                    [('week', '주 시작(월요일)', None), ('complaints', '민원', count)],
                ),
                source=src,
                note='월요일부터 일요일까지 모두 선택 기간에 드는 주만 표시합니다.',
            )
        )
    compare = [r for r in responses if (r['issue_share'] or 0) >= 0.001 or r['all_share'] >= 0.001][::-1]
    outcome = figure(
        70 + 62 * len(compare), showlegend=True, bargap=0.4, bargroupgap=0.08, legend_traceorder='reversed'
    )
    for key, name, color in (('all_share', '전체 이슈', QUIET), ('issue_share', '선택한 이슈', BLUE)):
        outcome.add_bar(
            y=['<br>'.join(textwrap.wrap(r['response'], 18)) for r in compare],
            x=[r[key] or 0 for r in compare],
            name=name,
            orientation='h',
            marker=dict(color=color, cornerradius=4),
            text=[pct(r[key]) for r in compare],
            textposition='outside',
            cliponaxis=False,
            hovertemplate=name + '<br>%{y}<br>%{text}<extra></extra>',
        )
    outcome.update_yaxes(showgrid=False)
    outcome.update_xaxes(
        visible=False, range=[0, max(max(r['issue_share'] or 0, r['all_share']) for r in compare) * 1.2]
    )
    parts.append(
        html.Div(
            [
                card(
                    '하위 이슈',
                    table(
                        sub,
                        [
                            ('sub_issue', '하위 이슈', None),
                            ('complaints', '민원', count),
                            ('share', '비중', pct),
                        ],
                    ),
                    source=src,
                ),
                card(
                    '처리 결과',
                    *chart(
                        outcome,
                        '처리 결과 비중 비교 막대그래프',
                        responses,
                        [
                            ('response', '처리 결과', None),
                            ('issue_complaints', '선택한 이슈', count),
                            ('issue_share', '비중', pct),
                            ('all_share', '전체 이슈 비중', pct),
                        ],
                    ),
                    source=src,
                    note='기업이 스스로 분류한 결과입니다.',
                ),
            ],
            className='two',
        )
    )
    return [head, *parts]


def statistics(store, first, last, product, issue):
    """통계분석: 미리 정한 기준으로 판정한 H1~H4. 저장된 분석 결과를 읽기만 한다."""
    res, snap = store.m3_results(), snapshot_of(store)
    how = 'python -m src.analysis'
    mix, relief = store.table('m3/h1_issue_mix.csv', how), store.table('m3/h3_relief_by_issue.csv', how)
    rules, series = (
        store.table('m3/h4_rules.csv', how),
        [r for r in store.table('m3/h4_series.csv', how) if r['issue'] == issue],
    )
    src = f"자료: CFPB 신용카드 민원 {count(res['rows'])}건 전체 · 접수 {snap['start']}~{snap['end']} · {snap['retrieved_at'][:10]} 수신 · 기간·카드 종류 필터가 적용되지 않는 고정 분석"
    head = heading(
        '통계분석', '실행 전에 확정한 기준으로 판정한 결과입니다. 구간은 기업 단위 부트스트랩 95%입니다.'
    )
    parts = [head]
    if store.query('bounds')[0]['complaints'] != res['rows']:
        parts.append(
            html.P(
                f'분석 결과가 현재 데이터베이스와 다릅니다. {how}를 다시 실행하세요.',
                className='warn',
                role='alert',
            )
        )
    h1, h2, h3, h4 = (res[k] for k in ('h1', 'h2', 'h3', 'h4'))
    verdict = lambda ok: '지지' if ok else '지지되지 않음'
    parts.append(
        card(
            '가설 판정',
            table(
                [
                    dict(
                        h='이슈 구성이 2024년과 2025년에 다르다',
                        v=verdict(h1['supported']),
                        k=f"Cramér's V {h1['cramers_v']:.3f} (변화는 작음), 기준을 충족한 이슈 {sum(r['meets_rule'] == 'True' for r in mix)}개",
                    ),
                    dict(
                        h='결제 내역 분쟁의 증가는 소수 기업에 한정되지 않는다',
                        v=verdict(h2['supported']),
                        k=f"기업 내부 변화의 비율 {pct(h2['within_share'], 0)} (기준 50% 초과)",
                    ),
                    dict(
                        h='금전적 구제 비율은 이슈에 따라 다르다',
                        v=verdict(h3['supported']),
                        k=f"조정 비율의 최대 차이 {h3['adjusted_spread'] * 100:.1f}%p",
                    ),
                    dict(
                        h='단순 규칙으로 주간 급증을 선별할 수 있다',
                        v='기준 충족' if h4['calibrated'] else '보정 실패',
                        k=f"가장 나은 규칙의 초과율 {pct(h4['exceedance'])} (목표 1%, 허용 3%)",
                    ),
                ],
                [('h', '가설', None), ('v', '판정', None), ('k', '근거', None)],
            ),
            source=src,
            note=f"민원 단위가 아닌 기업 단위로 불확실성을 계산했습니다. 유효 기업 수는 약 {h1['effective_companies']:.0f}개입니다.",
        )
    )

    rows = sorted(mix, key=lambda r: r['change'])
    f1 = figure(70 + 30 * len(rows), showlegend=True)
    for met, name, color in (('True', '판정 기준 충족', BLUE), ('False', '미충족', QUIET)):
        s = [r for r in rows if r['meets_rule'] == met]
        f1.add_scatter(
            y=[r['issue'] for r in s],
            x=[r['change'] * 100 for r in s],
            name=name,
            mode='markers',
            marker=dict(size=10, color=color),
            customdata=[[r['ci_low'] * 100, r['ci_high'] * 100] for r in s],
            error_x=dict(
                type='data',
                symmetric=False,
                array=[(r['ci_high'] - r['change']) * 100 for r in s],
                arrayminus=[(r['change'] - r['ci_low']) * 100 for r in s],
                thickness=2,
                width=0,
                color=color,
            ),
            hovertemplate='%{y}<br>%{x:+.2f}%p [%{customdata[0]:.2f}, %{customdata[1]:.2f}]<extra></extra>',
        )
    f1.update_yaxes(categoryorder='array', categoryarray=[r['issue'] for r in rows], showgrid=False)
    f1.update_xaxes(
        title_text='비중 변화 (2025년 − 2024년, %p)',
        title_font_color=MUTED,
        zeroline=True,
        zerolinecolor=MUTED,
    )
    parts.append(
        card(
            '이슈 비중의 변화',
            *chart(
                f1,
                '이슈별 비중 변화와 신뢰구간',
                rows[::-1],
                [
                    ('issue', '이슈', None),
                    ('change', '변화', points),
                    ('ci_low', '하한', points),
                    ('ci_high', '상한', points),
                ],
                wide=True,
            ),
            source=src,
        )
    )

    rows = sorted((r for r in relief if r['complaints'] >= 300), key=lambda r: r['rate'])
    f3 = figure(70 + 30 * len(rows), showlegend=True)
    f3.add_scatter(
        y=[r['issue'] for r in rows],
        x=[r['rate'] * 100 for r in rows],
        name='실제 비율과 95% 구간',
        mode='markers',
        marker=dict(size=10, color=BLUE),
        customdata=[[r['ci_low'] * 100, r['ci_high'] * 100] for r in rows],
        error_x=dict(
            type='data',
            symmetric=False,
            array=[(r['ci_high'] - r['rate']) * 100 for r in rows],
            arrayminus=[(r['rate'] - r['ci_low']) * 100 for r in rows],
            thickness=2,
            width=0,
            color=BLUE,
        ),
        hovertemplate='%{y}<br>실제 %{x:.1f}% [%{customdata[0]:.1f}, %{customdata[1]:.1f}]<extra></extra>',
    )
    f3.add_scatter(
        y=[r['issue'] for r in rows],
        x=[r['adjusted_rate'] * 100 for r in rows],
        name='조정 비율',
        mode='markers',
        marker=dict(size=10, color=ORANGE, symbol='diamond'),
        hovertemplate='%{y}<br>조정 %{x:.1f}%<extra></extra>',
    )
    f3.update_xaxes(title_text='금전적 구제로 종결된 비율 (%)', title_font_color=MUTED, rangemode='tozero')
    f3.update_yaxes(showgrid=False)
    parts.append(
        card(
            '이슈별 금전적 구제 비율',
            *chart(
                f3,
                '이슈별 금전적 구제 비율과 신뢰구간',
                rows[::-1],
                [
                    ('issue', '이슈', None),
                    ('complaints', '민원', count),
                    ('rate', '실제', pct),
                    ('ci_low', '하한', pct),
                    ('ci_high', '상한', pct),
                    ('adjusted_rate', '조정', pct),
                ],
                wide=True,
            ),
            source=src,
            note='300건 이상 이슈. 조정 비율은 기업, 연도, 카드 종류, 채널의 구성을 같게 맞춘 값입니다.',
        )
    )

    if series:
        hits = [
            r
            for r in series
            if r['nb_limit'] != '' and r['complaints'] > r['nb_limit'] and r['week'] >= '2024-12-30'
        ]
        f4 = figure(330, hovermode='x unified', showlegend=True)
        f4.add_scatter(
            x=[r['week'] for r in series],
            y=[r['nb_limit'] if r['nb_limit'] != '' else None for r in series],
            name='음이항 99% 상한',
            mode='lines',
            line=dict(color=MUTED, width=1.5, dash='6px,4px'),
            hovertemplate='상한 %{y:.0f}<extra></extra>',
        )
        f4.add_scatter(
            x=[r['week'] for r in series],
            y=[r['complaints'] for r in series],
            name='주간 민원',
            mode='lines',
            line=dict(color=BLUE, width=2),
            hovertemplate='민원 %{y:,}<extra></extra>',
        )
        f4.add_scatter(
            x=[r['week'] for r in hits],
            y=[r['complaints'] for r in hits],
            name='경보',
            mode='markers',
            marker=dict(size=11, color=ORANGE, line=dict(color='white', width=2)),
            hovertemplate='경보<extra></extra>',
        )
        f4.update_xaxes(type='date', showgrid=False, hoverformat='%Y-%m-%d 주', tickformat='%Y-%m', nticks=8)
        f4.update_yaxes(rangemode='tozero', tickformat=',', tickfont_color=MUTED)
        body = chart(
            f4,
            '주간 민원과 경보 상한 선그래프',
            [dict(r, nb_limit=r['nb_limit'] if r['nb_limit'] != '' else None) for r in series],
            [
                ('week', '주 시작', None),
                ('complaints', '민원', count),
                ('nb_limit', '상한', lambda x: '–' if x is None else count(x)),
            ],
        )
        note = f'{issue}: 2025년 평가 구간의 경보 {len(hits)}회. 경보는 확인된 사건이 아니라 검토 후보이며, 이 규칙은 보정에 실패해 운영에 채택하지 않았습니다.'
    else:
        body, note = (
            [
                message(
                    '이 이슈는 경보 분석 대상이 아닙니다',
                    '2024년 주당 평균이 20건 이상인 이슈만 분석했습니다. 위에서 다른 이슈를 선택하세요.',
                )
            ],
            None,
        )
    names = {'median + MAD': '중앙값 + MAD', 'Poisson': '포아송', 'negative binomial': '음이항'}
    parts.append(
        card(
            '주간 경보 규칙',
            *body,
            html.Div(
                table(
                    [dict(r, rule=names[r['rule']]) for r in rules],
                    [
                        ('rule', '규칙 (전체 이슈)', None),
                        ('alerts_2025', '2025년 경보', count),
                        ('exceedance_2025', '초과율', pct),
                    ],
                )
            ),
            source=src,
            note=note,
        )
    )
    return parts


def quality(store, first, last, product, issue):
    """데이터 품질: 완전성, 정합성 점검, 결측, 적재 기록."""
    snap, how = snapshot_of(store), 'python -m src.quality'
    checks, fields, imports = (
        store.table('phase1/checks.csv', how),
        store.table('phase1/field_profile.csv', how),
        store.query('imports'),
    )
    src = f"자료: {snap['source_url']} · Product = Credit card · 접수 {snap['start']}~{snap['end']} · {snap['retrieved_at'][:16].replace('T', ' ')} UTC 수신"
    failed = sum(r['failures'] > 0 for r in checks)
    return [
        heading('데이터 품질', '원천 파일이 빠짐없이, 바르게 적재됐는지 확인합니다.'),
        html.Div(
            [
                tile(
                    '적재된 민원',
                    f"{count(snap['db_rows'])}건",
                    f"CFPB 공표 {count(snap['api_count'])}건" if snap['api_count'] else 'CFPB 건수 미확인',
                ),
                tile(
                    '완전성',
                    '확인됨' if snap['coverage_verified'] else '미확인',
                    '공표 건수 = 추출 = DB 행 수',
                ),
                tile('정합성 점검', f'{len(checks) - failed} / {len(checks)}', '통과한 점검 수'),
                tile('원천 파일 생성', snap['published_at'][:10], f"수신 {snap['retrieved_at'][:10]}"),
            ],
            className='tiles',
        ),
        html.Div(
            [
                card(
                    '정합성 점검',
                    table(
                        [
                            dict(
                                name=CHECK_NAMES.get(r['check_name'], r['check_name']),
                                failures=r['failures'],
                                state='통과' if not r['failures'] else '실패',
                            )
                            for r in checks
                        ],
                        [('name', '점검', None), ('failures', '위반', count), ('state', '결과', None)],
                    ),
                    source=src,
                ),
                card(
                    '필드별 결측',
                    table(
                        fields,
                        [
                            ('field', '필드', None),
                            ('missing', '결측', count),
                            ('missing_share', '결측률', lambda x: pct(x, 2)),
                            ('distinct_values', '고유값', count),
                        ],
                    ),
                    source=src,
                    note='Company public response와 Tags의 빈칸은 오류가 아니라 선택 항목입니다. ZIP code는 가려진 값이 별도로 있습니다.',
                ),
            ],
            className='two',
        ),
        card(
            '적재 기록',
            table(
                imports,
                [
                    ('imported_at', '적재 시각 (UTC)', None),
                    ('rows_read', '읽음', count),
                    ('inserted', '추가', count),
                    ('changed', '변경', count),
                    ('unchanged', '동일', count),
                    ('invalid', '무효', count),
                ],
            ),
            source=src,
            note='같은 파일을 다시 적재해도 추가나 변경이 없어야 합니다.',
        ),
    ]


def analyst_baseline(store):
    """규칙 기반 방식의 채점 결과."""
    result = store.agent_evaluation()
    if not result:
        return message(
            '분석 Agent 평가를 아직 실행하지 않았습니다',
            'python -m src.agent.evaluate를 실행하면 결과가 나옵니다.',
        )
    of = lambda pair: f'{pair[0]} / {pair[1]}'
    labels = [
        ('passed', '모든 조건 통과'),
        ('tool', '도구 선택'),
        ('facts', '수치 일치'),
        ('grounded', '근거 없는 수치가 없음'),
        ('abstained_when_needed', '답할 수 없는 질문의 거절'),
    ]
    rows = [
        dict(
            name=label,
            dev=of(result['splits']['dev'][k]) if 'dev' in result['splits'] else '–',
            test=of(result['splits']['test'][k]) if 'test' in result['splits'] else '–',
        )
        for k, label in labels
    ]
    failures = [
        dict(id=r['id'], question=r['question'], failed=', '.join(FAILED.get(f, f) for f in r['failed']))
        for r in result['records']
        if not r['passed']
    ]
    return card(
        '새 분석 Agent: 규칙 기반 기준선',
        table(rows, [('name', '자동 조건', None), ('dev', '개발 문항', None), ('test', '시험 문항', None)]),
        html.Details(
            [
                html.Summary(f'통과하지 못한 문항 {len(failures)}개'),
                table(
                    failures,
                    [('id', '번호', None), ('question', '질문', None), ('failed', '실패한 조건', None)],
                ),
            ]
        ),
        source='자료: eval/m6_questions.json · 실제 CFPB 민원 스냅샷 · LLM 호출 없음',
        note='LLM을 붙이기 전의 비교 기준입니다. 규칙은 개발 문항만 보고 만들었습니다. 통과는 자동 조건을 만족했다는 뜻이며 답변 정확도가 아닙니다.',
    )


FAILED = {
    'status': '답변/거절 여부',
    'reason': '거절 이유',
    'tool': '도구',
    'arguments': '인자',
    'facts': '수치',
    'caveats': '주의 문구',
    'grounded': '근거',
    'direction': '증감 방향',
    'ran': '실행',
}


def ai(store, first, last, product, issue):
    """AI 평가: 규칙 기반 방식의 결과와 이전 카드 상담 Agent의 기록. 데이터와 문항이 달라 나란히 비교하지 않는다."""
    versions = {v: store.evaluation(v) for v in ('v3', 'v5')}
    old, new = ({r['id']: r for r in versions[v][1]} for v in ('v3', 'v5'))
    state = lambda r: '통과' if r['status'] == 'AUTO_PASS' else '검토 필요'
    rows = [
        dict(
            id=i,
            name=r['name'],
            v3=state(old[i]) if i in old else '–',
            v3s=float(old[i]['seconds']) if i in old else None,
            v5=state(r),
            v5s=float(r['seconds']),
        )
        for i, r in new.items()
    ]
    seconds = lambda x: '–' if x is None else f'{x:.1f}초'
    passed = lambda d: f"{sum(r['status'] == 'AUTO_PASS' for r in d.values())} / {len(d)}"
    meta = versions['v5'][0]
    return [
        heading(
            'AI 평가',
            '새 분석 Agent의 기준선과 이전 카드 상담 Agent의 기록입니다. 둘은 데이터와 문항이 달라 비교할 수 없습니다.',
        ),
        analyst_baseline(store),
        html.H2('이전 카드 상담 Agent (가상 카드 데이터)'),
        html.P('이 화면의 실제 민원과 관련이 없는 별도 기록입니다.', className='note'),
        html.Div(
            [
                tile('V3 자동 조건 통과', passed(old), '실제 LLM 호출, 1회'),
                tile('V5 자동 조건 통과', passed(new), '실제 LLM 호출, 1회'),
            ],
            className='tiles',
        ),
        card(
            '시나리오별 결과',
            table(
                rows,
                [
                    ('id', '번호', None),
                    ('name', '시나리오', None),
                    ('v3', 'V3', None),
                    ('v3s', 'V3 시간', seconds),
                    ('v5', 'V5', None),
                    ('v5s', 'V5 시간', seconds),
                ],
            ),
            source=f"자료: legacy/v3_live.zip, v5_live.zip · 가상 카드 거래 13개 시나리오 · 모델 {meta['model']} · 검색 {meta['retrieval']}",
            note='통과는 미리 정한 자동 조건을 만족했다는 뜻이며 답변의 정확도가 아닙니다. 일부 시나리오는 LLM 없이 규칙으로 처리됩니다. 두 버전은 호출 제한 방식이 달라 시간 차이를 성능 향상으로 볼 수 없습니다.',
        ),
    ]


# --- AI와 대화 ---

TOOL_NAMES = {
    'complaint_counts': '민원 건수',
    'top_issues': '이슈 순위',
    'compare_year': '전년 비교',
    'weekly_issue': '주별 추이',
    'response_summary': '기업 응답',
    'alert_detail': '경보 내역',
    'hypothesis_result': '가설 검정 결과',
    'data_status': '데이터 상태',
}
FAILURES = {
    'quota': '무료 사용 한도에 도달했습니다. 한도가 풀린 뒤 다시 질문하세요.',
    'auth': 'API 키를 확인하지 못했습니다. 키를 다시 입력하고 화면을 다시 실행하세요.',
}


def ask_page(live, turns=()):
    """대화 화면. live가 없으면 켜는 방법만 안내한다."""
    lead = heading(
        'AI와 대화',
        '2024~2025년 신용카드 민원 데이터에 대해 대화합니다. 앞에서 나눈 내용을 이어서 말해도 됩니다.',
    )
    if not live:
        return [
            lead,
            message(
                'AI 대화가 꺼져 있습니다',
                'GROQ_API_KEY를 입력한 터미널에서 python -m src.dashboard.app --live로 실행하면 켜집니다. 질문할 때마다 무료 사용 한도를 씁니다.',
            ),
        ]
    return [
        lead,
        dcc.Store(id='pending'),
        html.Div(
            [
                html.Div(transcript(turns), id='transcript', **{'aria-live': 'polite'}),
                html.Div(
                    [
                        html.Div(id='pending-text', className='bubble mine'),
                        html.Div(
                            '답변을 쓰고 있습니다… 무료 한도의 분당 제한 때문에 1분 넘게 걸릴 수 있습니다.',
                            className='bubble note',
                            role='status',
                        ),
                    ],
                    id='waiting',
                    hidden=True,
                ),
            ],
            className='chat',
            id='chat',
        ),
        html.P(id='ask-error', className='ask-error', role='alert'),
        html.Div(
            [
                html.Label('메시지', htmlFor='question', className='hidden-label'),
                dcc.Input(
                    id='question',
                    type='text',
                    value='',
                    maxLength=MAX_QUESTION,
                    placeholder='메시지를 입력하세요',
                    autoComplete='off',
                ),
                html.Button('보내기', id='send', n_clicks=0),
                html.Button('새 대화', id='reset', n_clicks=0, className='plain'),
            ],
            className='ask',
        ),
        html.P(
            '대화 내용과 집계 결과가 Groq의 AI 모델로 전송됩니다. 개인정보를 입력하지 마세요. 앞 대화를 이어받는 기능은 아직 정식으로 평가하지 않았습니다.',
            className='note',
        ),
    ]


GREETING = '안녕하세요. 카드 민원 데이터에 대해 물어보세요.\n예: 2025년 민원 중 수수료·이자 이슈의 비중은 얼마인가요?\n답을 들은 뒤 "그럼 2024년은?"처럼 이어서 말해도 됩니다.'


def transcript(turns):
    """인사말과 지금까지의 대화."""
    return [html.Div(GREETING, className='bubble'), *(turn_view(t) for t in turns or [])]


def turn_view(turn):
    """대화 한 번: 바꾼 질문, 거절 이유, 답변, 조회 근거."""
    refused = (
        turn['status'] != 'answered' and turn['reason'] != 'needs_period'
    )  # 기간을 되묻는 것은 거절이 아니라 대화의 일부다
    reason = {'unverified': '근거를 확인하지 못함', 'unclear': '질문을 이해하지 못함'}.get(
        turn['reason']
    ) or REASONS.get(turn['reason'], '')
    body = []
    if turn['understood'] != turn['question']:
        body.append(html.P(f"이렇게 이해했습니다: {turn['understood']}", className='note'))
    if refused:
        body.append(html.P(f'답변하지 않음 · {reason}', className='refused'))
    body.append(html.P(turn['text'], className='answer'))
    rows = [
        dict(
            tool=TOOL_NAMES.get(c['name'], c['name']),
            args=', '.join(map(str, c['args'].values())) or '–',
            fact=f['name'],
            value=f"{f['value']:,}{f['unit']}",
        )
        for c in turn['calls']
        if c['ok']
        for f in c['facts']
    ]
    if rows:
        body.append(
            html.Details(
                [
                    html.Summary('근거 보기'),
                    table(
                        rows,
                        [
                            ('tool', '조회', None),
                            ('args', '조건', None),
                            ('fact', '항목', None),
                            ('value', '값', str),
                        ],
                    ),
                ]
            )
        )
    return html.Div([html.Div(turn['question'], className='bubble mine'), html.Div(body, className='bubble')])


def answer(chat, question, turns):
    """(대화 기록, 입력창 글, 오류)를 돌려준다. 실패하면 다시 보낼 수 있게 질문을 입력창에 되돌린다."""
    if not chat or not (question or '').strip():
        return no_update, no_update, no_update
    try:
        return [*(turns or []), chat.ask(question, turns or [])], no_update, ''
    except ProviderError as error:
        return (
            no_update,
            question,
            FAILURES.get(error.kind, 'AI 서비스에 연결하지 못했습니다. 잠시 뒤 다시 시도하세요.'),
        )
    except Exception as error:  # 메시지에 요청 내용이 있을 수 있어 오류 종류만 남긴다
        logging.error('question failed: %s', type(error).__name__)
        return no_update, question, '답변을 만드는 중 오류가 났습니다.'


RENDER = {'/': overview, '/issues': explorer, '/statistics': statistics, '/quality': quality, '/ai': ai}


def render(store, path, first, last, product, issue):
    """현재 조건에 맞는 화면을 만든다. 실패해도 빈 화면 대신 안내를 보여 준다."""
    if path not in RENDER:
        return message('페이지를 찾을 수 없습니다', '왼쪽 메뉴에서 화면을 선택하세요.')
    try:
        if 'period' in FILTERS.get(path, ()):
            if not first or not last:
                return message('기간을 선택하세요', '시작 월과 종료 월이 모두 필요합니다.')
            if first > last:
                return message('기간을 확인하세요', '시작 월이 종료 월보다 늦습니다.')
        if 'issue' in FILTERS.get(path, ()) and not issue:
            return message('이슈를 선택하세요', '위 목록에서 이슈를 하나 고르면 결과가 나옵니다.')
        return RENDER[path](store, first, last, product, issue)
    except DataMissing as error:
        return message('아직 표시할 데이터가 없습니다', str(error))
    except Exception:
        logging.exception('page %s failed', path)
        return message(
            '화면을 만들지 못했습니다',
            '데이터를 읽는 중 오류가 났습니다. 자세한 내용은 실행 중인 터미널에 있습니다.',
            error=True,
        )


def months_between(first, last):
    """두 달 사이의 모든 달(YYYY-MM)."""
    y, m, out = int(first[:4]), int(first[5:]), []
    while f'{y}-{m:02d}' <= last:
        out.append(f'{y}-{m:02d}')
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    return out


def create_app(store=None, chat=None):
    """화면과 동작을 연결한다. chat은 src.chat.Conversation이고, None이면 AI 대화를 끈다."""
    store = store or Store()
    try:
        b = store.query('bounds')[0]
        months = months_between(b['first_month'], b['last_month']) if b['complaints'] else []
        products, issues = (
            [r['sub_product'] for r in store.query('products')],
            [r['issue'] for r in store.query('issues')],
        )
    except DataMissing:
        months, products, issues = [], [], []
    app = Dash(__name__, title='Card Intelligence', update_title=None, suppress_callback_exceptions=True)
    drop = lambda i, label, options, value, cls='', **kw: html.Div(
        [html.Label(label, htmlFor=i), dcc.Dropdown(options, value, id=i, clearable=False, **kw)],
        id=f'{i}-box',
        className=cls,
    )
    app.layout = html.Div(
        [
            dcc.Location(id='url'),
            dcc.Store(id='turns', data=[]),
            html.Aside(
                [
                    html.P('Card Intelligence Platform', className='brand'),
                    html.Nav(id='nav', **{'aria-label': '주 메뉴'}),
                ],
                className='side',
            ),
            html.Main(
                [
                    html.Div(
                        [
                            drop('first', '시작 월', months, months[-12:][0] if months else None),
                            drop('last', '종료 월', months, months[-1] if months else None),
                            drop(
                                'product',
                                '카드 종류',
                                [{'label': '전체', 'value': ''}]
                                + [{'label': p, 'value': p} for p in products],
                                '',
                                'mid',
                                searchable=False,
                            ),
                            drop('issue', '이슈', issues, issues[0] if issues else None, 'wide'),
                        ],
                        className='filters',
                        id='filters',
                    ),
                    dcc.Loading(
                        html.Div(id='page'),
                        type='dot',
                        color=BLUE,
                        delay_show=300,
                        target_components={'page': 'children'},
                    ),
                ]
            ),
        ],
        className='shell',
    )

    @app.callback(
        Output('page', 'children'),
        Input('url', 'pathname'),
        Input('first', 'value'),
        Input('last', 'value'),
        Input('product', 'value'),
        Input('issue', 'value'),
        State('turns', 'data'),
    )
    def show(path, first, last, product, issue, turns):
        return ask_page(chat, turns) if path == '/ask' else render(store, path, first, last, product, issue)

    @app.callback(
        Output('nav', 'children'),
        Output('first-box', 'hidden'),
        Output('last-box', 'hidden'),
        Output('product-box', 'hidden'),
        Output('issue-box', 'hidden'),
        Output('filters', 'hidden'),
        Input('url', 'pathname'),
    )
    def frame(path):
        on = FILTERS.get(path, set())
        links = [dcc.Link(name, href=href, className='on' if href == path else '') for href, name in PAGES]
        return links, 'period' not in on, 'period' not in on, 'product' not in on, 'issue' not in on, not on

    @app.callback(
        Output('pending', 'data'),
        Output('pending-text', 'children'),
        Output('question', 'value', allow_duplicate=True),
        Input('send', 'n_clicks'),
        Input('question', 'n_submit'),
        State('question', 'value'),
        prevent_initial_call=True,
    )
    def send(clicks, submits, question):
        """질문을 화면에 바로 표시한다. 오래 걸리는 답변은 아래 reply()가 맡는다."""
        return (
            (dict(text=question, n=[clicks, submits]), question, '')
            if (question or '').strip()
            else (no_update, no_update, no_update)
        )

    @app.callback(
        Output('turns', 'data'),
        Output('question', 'value'),
        Output('ask-error', 'children'),
        Input('pending', 'data'),
        State('turns', 'data'),
        running=[
            (Output('send', 'disabled'), True, False),
            (Output('reset', 'disabled'), True, False),
            (Output('question', 'disabled'), True, False),
            (Output('waiting', 'hidden'), False, True),
        ],
        prevent_initial_call=True,
    )
    def reply(pending, turns):
        return answer(chat, (pending or {}).get('text'), turns)

    @app.callback(
        Output('turns', 'data', allow_duplicate=True), Input('reset', 'n_clicks'), prevent_initial_call=True
    )
    def reset(clicks):
        return [] if clicks else no_update

    @app.callback(Output('transcript', 'children'), Input('turns', 'data'), prevent_initial_call=True)
    def redraw(turns):
        return transcript(turns)

    # 새 메시지가 보이도록 맨 아래로 내린다
    app.clientside_callback(
        "function(){setTimeout(function(){var c=document.getElementById('chat');if(c){c.scrollTop=c.scrollHeight;}},50);return window.dash_clientside.no_update;}",
        Output('chat', 'title'),
        Input('transcript', 'children'),
        Input('pending-text', 'children'),
    )
    return app


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8050)
    p.add_argument('--db', default='data/complaints.db')
    p.add_argument(
        '--live', action='store_true', help='allow questions to the AI; needs GROQ_API_KEY and uses its quota'
    )
    a = p.parse_args()
    store, chat = Store(a.db), None
    if a.live:
        from src.agent.live import GroqBackend
        from src.agent.llm import LLMAgent
        from src.agent.tools import Tools
        from src.chat import Conversation

        backend = GroqBackend.from_environment()
        chat = Conversation(LLMAgent(backend, Tools(store)), backend)
    create_app(store, chat).run(host='127.0.0.1', port=a.port, debug=False)


if __name__ == '__main__':
    main()
