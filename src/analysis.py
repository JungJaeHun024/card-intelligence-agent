"""docs/ANALYSIS_PLAN.md에 미리 정한 가설 H1~H4를 계산해 outputs/m3/에 CSV와 results.json으로 저장한다.

기업은 익명 이름으로만 나온다. 민원이 가장 많은 기업이 C01, 그다음이 C02다.
requirements-analysis.txt의 패키지가 필요하다.
"""

import argparse, json, sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import optimize, stats
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests

SEED, REPS = 20261228, 2000
PURCHASE = 'Problem with a purchase shown on your statement'
SQL = '''SELECT complaint_id, received_date, issue, coalesce(sub_issue,'') AS sub_issue, company, response, timely,
 coalesce(state,'') AS state, sub_product, submitted_via FROM complaints ORDER BY CAST(complaint_id AS INTEGER)'''


def load(db_path):
    """민원을 읽고 연도, 익명 기업 이름, 기업 그룹(상위 10개와 기타)을 붙인다."""
    db = sqlite3.connect(f'{Path(db_path).resolve().as_uri()}?mode=ro', uri=True)
    try:
        df = pd.read_sql_query(SQL, db)
    finally:
        db.close()
    df['year'] = df.received_date.str[:4].astype(int)
    order = df.company.value_counts(sort=False).sort_index().sort_values(ascending=False, kind='stable').index
    labels = {c: f'C{i:02d}' for i, c in enumerate(order, 1)}
    df['company'] = df.company.map(labels)
    df['group'] = df.company.where(df.company.isin([f'C{i:02d}' for i in range(1, 11)]), 'Other')
    return df


def bootstrap_weights(n_clusters, reps=REPS, seed=SEED):
    """기업을 복원추출할 때 각 기업이 몇 번 뽑혔는지를 반복 횟수만큼 만든다.

    민원이 소수 기업에 몰려 있어 민원이 아니라 기업을 다시 뽑는다.
    """
    return np.random.default_rng(seed).multinomial(n_clusters, np.full(n_clusters, 1 / n_clusters), size=reps)


def interval(samples):
    """부트스트랩 결과의 95% 백분위 구간."""
    return np.percentile(samples, [2.5, 97.5], axis=0)


# --- H1, H2: 이슈 구성의 변화 ---


def cube(df, issues):
    """기업 × 이슈 × 연도(2024, 2025)의 민원 건수와 기업 순서를 돌려준다."""
    c = df.groupby(['company', 'issue', 'year']).size().unstack(['issue', 'year'], fill_value=0)
    c = c.reindex(columns=pd.MultiIndex.from_product([issues, [2024, 2025]]), fill_value=0)
    return c.to_numpy().reshape(len(c), len(issues), 2), list(c.index)


def share_change(counts):
    """이슈별 2025년 비중에서 2024년 비중을 뺀 값. 마지막 두 축이 이슈와 연도여야 한다."""
    share = counts / counts.sum(axis=-2, keepdims=True)
    return share[..., 1] - share[..., 0]


def h1(df):
    """H1: 이슈 구성이 2024년과 2025년에 다른가.

    비중 변화가 1%p 이상이고, 기업 단위 95% 구간이 0을 포함하지 않으며, 반복 의심 민원이나 2025년 1월을
    빼도 방향이 같은 이슈가 하나라도 있으면 지지한다.
    """
    issues = list(df.issue.value_counts().index)
    counts, _ = cube(df, issues)
    table = counts.sum(axis=0)
    chi2, p, dof, expected = stats.chi2_contingency(table, correction=False)
    n = table.sum()
    residual = (table - expected) / np.sqrt(
        expected * (1 - table.sum(1, keepdims=True) / n) * (1 - table.sum(0, keepdims=True) / n)
    )
    adjusted_p = multipletests(2 * stats.norm.sf(np.abs(residual[:, 1])), alpha=0.05, method='fdr_bh')[1]
    w = bootstrap_weights(len(counts))
    low, high = interval(share_change(np.einsum('rc,ciy->riy', w, counts)))
    keys = [
        'received_date',
        'sub_product',
        'issue',
        'sub_issue',
        'company',
        'response',
        'state',
        'submitted_via',
        'timely',
    ]
    change = lambda d: share_change(cube(d, issues)[0].sum(0))
    month = df.received_date.str[5:7]
    monthly = np.array([change(df[month == m]) for m in sorted(month.unique())])
    base = share_change(table)
    out = pd.DataFrame(
        {
            'issue': issues,
            'n_2024': table[:, 0],
            'n_2025': table[:, 1],
            'share_2024': table[:, 0] / table[:, 0].sum(),
            'share_2025': table[:, 1] / table[:, 1].sum(),
            'change': base,
            'ci_low': low,
            'ci_high': high,
            'adj_residual_2025': residual[:, 1],
            'p_bh': adjusted_p,
            'change_deduplicated': change(df.drop_duplicates(keys)),
            'change_without_jan_2025': change(df[df.received_date.str[:7] != '2025-01']),
            'months_same_sign': (np.sign(monthly) == np.sign(base)).sum(0),
        }
    )
    out['meets_rule'] = (
        (out.change.abs() >= 0.01)
        & (out.ci_low * out.ci_high > 0)
        & (np.sign(out.change_deduplicated) == np.sign(out.change))
        & (np.sign(out.change_without_jan_2025) == np.sign(out.change))
    )
    size = df.company.value_counts(normalize=True)
    return out, dict(
        chi2=chi2,
        dof=int(dof),
        p=p,
        cramers_v=float(np.sqrt(chi2 / n)),
        min_expected=float(expected.min()),
        companies=len(counts),
        effective_companies=float(1 / (size**2).sum()),
        supported=bool(out.meets_rule.any()),
    )


def kitagawa(n, k):
    """전체 비중의 변화를 기업 내부의 변화와 기업 구성의 변화로 나눈다. n, k는 기업 × 연도 건수다."""
    weight = n / n.sum(0)
    rate = np.divide(k, n, out=np.zeros(k.shape), where=n > 0)
    # 한 해에만 있는 기업은 그해의 비율을 양쪽에 써서 구성 변화로만 센다.
    for a, b in ((0, 1), (1, 0)):
        rate[:, a] = np.where(n[:, a] > 0, rate[:, a], rate[:, b])
    within = ((rate[:, 1] - rate[:, 0]) * weight.mean(1)).sum()
    mix = ((weight[:, 1] - weight[:, 0]) * rate.mean(1)).sum()
    return within, mix


def h2(df, issue=PURCHASE):
    """H2: 결제 내역 분쟁의 비중 증가가 소수 기업에 한정되지 않는가.

    상위 10개 기업을 하나씩 빼도 증가가 1%p 이상이고, 기업 내부 변화가 증가분의 절반을 넘으면 지지한다.
    """
    issues = list(df.issue.value_counts().index)
    counts, companies = cube(df, issues)
    j = issues.index(issue)
    total = share_change(counts.sum(0))[j]
    rows = [dict(excluded='none', change=total)]
    for label in sorted(set(df.group) - {'Other'}):
        rows.append(
            dict(excluded=label, change=share_change(np.delete(counts, companies.index(label), 0).sum(0))[j])
        )
    out = pd.DataFrame(rows)
    n, k = counts.sum(1), counts[:, j]
    within, mix = kitagawa(n, k)
    big = (n >= 100).all(1)
    rose = k[big, 1] / n[big, 1] > k[big, 0] / n[big, 0]
    return out, dict(
        change=total,
        within=within,
        mix=mix,
        within_share=within / total,
        min_leave_one_out=out.change.min(),
        companies_100_plus=int(big.sum()),
        companies_rising=int(rose.sum()),
        supported=bool(out.change.min() >= 0.01 and within / total > 0.5),
    )


# --- H3: 금전적 구제 비율 ---

FACTORS = ['issue', 'year', 'sub_product', 'submitted_via', 'group']


def design(cells, factors, levels):
    """범주형 요인을 더미 변수로 바꾼 회귀 설계 행렬."""
    parts = [pd.Series(1.0, index=cells.index, name='const')]
    for f in factors:
        parts.append(
            pd.get_dummies(
                pd.Categorical(cells[f], levels[f]), prefix=f, drop_first=True, dtype=float
            ).set_index(cells.index)
        )
    return pd.concat(parts, axis=1)


def logloss(k, n, p):
    """민원 한 건당 평균 로그손실. 낮을수록 예측이 정확하다."""
    return float(-(k * np.log(p) + (n - k) * np.log1p(-p)).sum() / n.sum())


def h3(df, minimum=300):
    """H3: 금전적 구제 비율이 이슈에 따라 다른가.

    기업, 연도, 카드 종류, 채널을 맞춘 조정 비율의 최대 차이가 5%p 이상이고, 기업 정보에 이슈를 더한 모형이
    2025년을 더 잘 예측하면 지지한다. 모형 비교는 2024년으로 학습하고 2025년으로 평가한다.
    """
    d = df[df.response != 'In progress']
    d = d.assign(relief=(d.response == 'Closed with monetary relief').astype(int))
    cells = d.groupby(FACTORS + ['company']).relief.agg(['sum', 'size']).reset_index()
    y = np.column_stack([cells['sum'], cells['size'] - cells['sum']])
    issues = list(d.issue.value_counts().index)
    levels = {f: list(d[f].value_counts().index) for f in FACTORS}
    X = design(cells, FACTORS, levels)
    fit = sm.GLM(y, X, family=sm.families.Binomial()).fit()

    def standardise(params, issue):
        """모든 민원이 이 이슈였고 나머지 조건은 그대로라고 할 때의 평균 예측 비율."""
        return np.average(
            fit.family.link.inverse(design(cells.assign(issue=issue), FACTORS, levels).to_numpy() @ params),
            weights=cells['size'],
        )

    adjusted = [standardise(fit.params.to_numpy(), i) for i in issues]

    g = d.groupby(['company', 'issue']).relief.agg(['sum', 'size']).unstack('issue', fill_value=0)
    k, n = g['sum'][issues].to_numpy(), g['size'][issues].to_numpy()
    w = bootstrap_weights(len(k))
    with np.errstate(invalid='ignore', divide='ignore'):
        rates = (w @ k) / (w @ n)
        low, high = np.nanpercentile(rates, [2.5, 97.5], axis=0)
    drop = np.array(
        [
            (k.sum(0) - k[i]) / (n.sum(0) - n[i])
            for i in [list(g.index).index(c) for c in sorted(set(d.group) - {'Other'})]
        ]
    )
    out = pd.DataFrame(
        dict(
            issue=issues,
            complaints=n.sum(0),
            relief=k.sum(0),
            rate=k.sum(0) / n.sum(0),
            ci_low=low,
            ci_high=high,
            adjusted_rate=adjusted,
            leave_one_out_min=drop.min(0),
            leave_one_out_max=drop.max(0),
        )
    )

    train, test = cells.year == 2024, cells.year == 2025
    models = []
    for name, factors in [
        ('constant', []),
        ('issue', ['issue']),
        ('company', ['group']),
        ('company + issue', ['group', 'issue']),
        ('company + issue + product + channel', ['group', 'issue', 'sub_product', 'submitted_via']),
    ]:
        Z = design(cells, factors, levels)
        m = sm.GLM(y[train], Z[train], family=sm.families.Binomial()).fit()
        p = np.asarray(m.predict(Z[test]))
        models.append(
            dict(
                model=name,
                logloss_2025=logloss(cells['sum'][test], cells['size'][test], p),
                predicted_rate=float(np.average(p, weights=cells['size'][test])),
                actual_rate=float(cells['sum'][test].sum() / cells['size'][test].sum()),
            )
        )
    models = pd.DataFrame(models)
    loss = models.set_index('model').logloss_2025
    big = out[out.complaints >= minimum]
    spread = float(big.adjusted_rate.max() - big.adjusted_rate.min())
    return (
        out,
        models,
        dict(
            converged=bool(fit.converged),
            adjusted_spread=spread,
            overall_rate=float(d.relief.mean()),
            supported=bool(spread >= 0.05 and loss['company + issue'] < loss['company']),
        ),
    )


# --- H4: 주간 경보 ---


def weekly(df):
    """월~일이 모두 기간에 드는 주의 이슈별 건수. 민원이 없는 주도 0으로 남긴다."""
    day = pd.to_datetime(df.received_date)
    monday = day - pd.to_timedelta(day.dt.day_of_week, unit='D')
    t = df.groupby([monday, 'issue']).size().unstack(fill_value=0)
    t = t.reindex(pd.date_range(t.index.min(), t.index.max(), freq='7D'), fill_value=0)
    return t[(t.index >= day.min()) & (t.index + pd.Timedelta(days=6) <= day.max())]


def nb_alpha(y, mu):
    """평균이 주어졌을 때 음이항 분산(mu + alpha*mu^2)의 alpha를 최대가능도로 추정한다."""

    def negative(log_alpha):
        """음의 로그가능도."""
        r = np.exp(-log_alpha)
        return -stats.nbinom.logpmf(y, r, r / (r + mu)).sum()

    return float(np.exp(optimize.minimize_scalar(negative, bounds=(-14, 3), method='bounded').x))


def h4(df, minimum=20, window=8, q=0.99):
    """H4: 단순 규칙으로 주간 급증을 골라낼 수 있는가.

    직전 8주로 상한을 정하는 세 규칙(중앙값 + MAD, 포아송, 음이항)을 비교한다. 산포는 2024년으로 추정하고
    2025년에서 실제 초과율을 잰다.
    """
    t = weekly(df)
    is_2024 = t.index <= '2024-12-29'
    issues = [i for i in df.issue.value_counts().index if t.loc[is_2024, i].mean() >= minimum]
    t = t[issues]
    past = t.shift(1).rolling(window)
    mean, median = past.mean(), past.median()
    mad = t.shift(1).rolling(window).apply(lambda x: np.median(np.abs(x - np.median(x))), raw=True)
    fit = is_2024 & mean.notna().all(axis=1).to_numpy()
    alpha = {i: nb_alpha(t.loc[fit, i].to_numpy(), mean.loc[fit, i].to_numpy()) for i in issues}
    r = pd.Series({i: 1 / a for i, a in alpha.items()})
    limits = {
        'median + MAD': median + stats.norm.ppf(q) * 1.4826 * mad,
        'Poisson': pd.DataFrame(stats.poisson.ppf(q, mean), t.index, issues),
        'negative binomial': pd.DataFrame(
            stats.nbinom.ppf(q, r.to_numpy(), r.to_numpy() / (r.to_numpy() + mean.to_numpy())),
            t.index,
            issues,
        ),
    }
    test = ~is_2024
    errors = pd.DataFrame(
        [
            dict(forecast=name, mae_2025=float((t - f)[test].abs().to_numpy().mean()))
            for name, f in [('previous week', t.shift(1)), ('8-week mean', mean), ('8-week median', median)]
        ]
    )
    rules, per_issue = [], []
    for name, limit in limits.items():
        alert = t > limit
        a = alert[test]
        rules.append(
            dict(
                rule=name,
                series_weeks=int(a.size),
                alerts_2025=int(a.to_numpy().sum()),
                exceedance_2025=float(a.to_numpy().mean()),
                exceedance_2024=float(alert[fit].to_numpy().mean()),
                weeks_with_alert=int(a.any(axis=1).sum()),
                weeks=int(test.sum()),
            )
        )
        per_issue += [
            dict(rule=name, issue=i, alerts_2025=int(a[i].sum()), nb_alpha=alpha[i]) for i in issues
        ]
    rules = pd.DataFrame(rules)
    best = rules.iloc[(rules.exceedance_2025 - (1 - q)).abs().argmin()]
    nb = limits['negative binomial']
    alerts = pd.DataFrame(
        [
            dict(
                week=str(w.date()),
                issue=i,
                complaints=int(t.at[w, i]),
                expected=float(mean.at[w, i]),
                limit=float(nb.at[w, i]),
            )
            for w in t.index[test]
            for i in issues
            if t.at[w, i] > nb.at[w, i]
        ],
        columns=['week', 'issue', 'complaints', 'expected', 'limit'],
    )
    series = pd.concat({'complaints': t.stack(), 'expected': mean.stack(), 'nb_limit': nb.stack()}, axis=1)
    series = series.rename_axis(['week', 'issue']).reset_index()
    return (
        errors,
        rules,
        pd.DataFrame(per_issue),
        alerts,
        series,
        dict(
            issues=len(issues),
            chosen=best.rule,
            exceedance=float(best.exceedance_2025),
            calibrated=bool(best.exceedance_2025 <= 0.03),
        ),
    )


# --- 결과를 본 뒤의 민감도 점검. 판정에는 쓰지 않는다 ---


def post_hoc(df, alerts, h4_issues, issue=PURCHASE):
    """결과를 본 뒤의 민감도 점검. H2·H4 판정과 H3의 개선 폭이 계획의 선택에 얼마나 좌우되는지 본다."""
    issues = list(df.issue.value_counts().index)
    counts, _ = cube(df, issues)
    n, k = counts.sum(1), counts[:, issues.index(issue)]
    weight = n / n.sum(0)
    both = (n > 0).all(1)
    rate = np.divide(k, n, out=np.zeros(k.shape), where=n > 0)
    step = np.where(both, rate[:, 1] - rate[:, 0], 0)
    w = bootstrap_weights(len(n))
    # 뽑히지 않은 기업은 가중치가 0이라 kitagawa 계산에서 저절로 빠진다.
    share = np.array([(lambda a, b: a / (a + b))(*kitagawa(n * r[:, None], k * r[:, None])) for r in w])
    within = np.array([kitagawa(n * r[:, None], k * r[:, None])[0] for r in w])
    total = share_change(counts.sum(0))[issues.index(issue)]
    out = dict(
        h2_within_share_2024_weights=float((step * weight[:, 0]).sum() / total),
        h2_within_share_2025_weights=float((step * weight[:, 1]).sum() / total),
        h2_within_ci=[float(x) for x in interval(within)],
        h2_within_share_ci=[float(x) for x in interval(share)],
    )

    d = df[df.response != 'In progress']
    d = d.assign(relief=(d.response == 'Closed with monetary relief').astype(int))
    cells = d.groupby(['group', 'issue', 'year', 'company']).relief.agg(['sum', 'size']).reset_index()
    levels = {f: list(d[f].value_counts().index) for f in ('group', 'issue')}
    y = np.column_stack([cells['sum'], cells['size'] - cells['sum']])
    train, test = (cells.year == 2024).to_numpy(), (cells.year == 2025).to_numpy()
    losses = []
    for factors in (['group'], ['group', 'issue']):
        Z = design(cells, factors, levels).to_numpy()
        q = sm.GLM(y[train], Z[train], family=sm.families.Binomial()).fit().predict(Z[test])
        c = cells[test]
        losses.append(-(c['sum'] * np.log(q) + (c['size'] - c['sum']) * np.log1p(-q)))
    c = cells[test].assign(gain=losses[0] - losses[1]).groupby('company')[['gain', 'size']].sum().to_numpy()
    b = bootstrap_weights(len(c)) @ c
    out.update(
        h3_logloss_gain=float(c[:, 0].sum() / c[:, 1].sum()),
        h3_logloss_gain_ci=[float(x) for x in interval(b[:, 0] / b[:, 1])],
    )

    january = alerts.week.between('2024-12-30', '2025-01-27')
    out.update(
        h4_alerts_in_january_weeks=int(january.sum()),
        h4_exceedance_without_january=float((~january).sum() / (h4_issues * (52 - 5))),
    )
    return out


def run(db_path, out):
    """H1~H4와 사후 점검을 실행하고 표와 results.json을 저장한다."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df = load(db_path)
    tables, results = {}, {'rows': len(df), 'seed': SEED, 'bootstrap_reps': REPS}
    tables['h1_issue_mix'], results['h1'] = h1(df)
    tables['h2_leave_one_out'], results['h2'] = h2(df)
    tables['h3_relief_by_issue'], tables['h3_models'], results['h3'] = h3(df)
    (
        tables['h4_forecast'],
        tables['h4_rules'],
        tables['h4_rules_by_issue'],
        tables['h4_alerts'],
        tables['h4_series'],
        results['h4'],
    ) = h4(df)
    results['post_hoc'] = post_hoc(df, tables['h4_alerts'], results['h4']['issues'])
    for name, t in tables.items():
        t.to_csv(out / f'{name}.csv', index=False, encoding='utf-8', float_format='%.6g', lineterminator='\n')
    (out / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    return tables, results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db', default='data/complaints.db')
    p.add_argument('--out', default='outputs/m3')
    a = p.parse_args()
    tables, results = run(a.db, a.out)
    pd.set_option('display.width', 220, 'display.max_columns', 30, 'display.max_colwidth', 45)
    for name, t in tables.items():
        if name != 'h4_series':
            print(f'== {name}\n{t.round(4).to_string(index=False)}')
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
