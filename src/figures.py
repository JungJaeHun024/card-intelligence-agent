"""outputs/m3/*.csv로 보고서에 넣을 그래프를 그린다. src.analysis를 먼저 실행해야 한다."""

import argparse
from pathlib import Path
import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd

INK, MUTED, GRID = '#191919', '#666666', '#e6e6e6'
BLUE, ORANGE, QUIET = '#257de0', '#f47230', '#a8a8a8'
SOURCE = '자료: CFPB Consumer Complaint Database, 신용카드 민원 165,967건 (2024-01~2025-12, 2026-12-28 수신)'
plt.rcParams.update(
    {
        'font.family': ['Malgun Gothic', 'DejaVu Sans'],
        'axes.unicode_minus': False,
        'font.size': 10,
        'text.color': INK,
        'axes.edgecolor': GRID,
        'xtick.color': MUTED,
        'ytick.color': INK,
        'axes.labelcolor': MUTED,
    }
)


def finish(fig, path, title, note, top):
    """제목, 주석, 자료 출처를 넣고 저장한다."""
    fig.suptitle(title, x=0.02, y=0.985, ha='left', va='top', fontsize=13, fontweight='bold')
    fig.text(0.02, 0.01, note + '\n' + SOURCE, fontsize=8, color=MUTED, va='bottom')
    fig.tight_layout(rect=(0, 0.08, 1, top))
    fig.savefig(path, dpi=150, facecolor='white')
    plt.close(fig)


def bare(ax, axis='x'):
    """필요 없는 테두리와 눈금을 지우고 한 방향의 격자만 남긴다."""
    ax.spines[['top', 'right', 'left']].set_visible(False)
    ax.grid(axis=axis, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def short(name):
    """그래프에 넣기에 긴 이슈 이름을 줄인다."""
    return {
        'Problem with a company\'s investigation into an existing problem': 'Problem with a company\'s investigation',
        'Advertising and marketing, including promotional offers': 'Advertising and marketing',
        'Credit monitoring or identity theft protection services': 'Credit monitoring / identity protection',
    }.get(name, name)


def issue_mix(src, out):
    """H1: 이슈별 비중 변화와 95% 구간."""
    t = pd.read_csv(src / 'h1_issue_mix.csv').head(12).sort_values('change')
    fig, ax = plt.subplots(figsize=(9, 5.6))
    for y, r in enumerate(t.itertuples()):
        color = BLUE if r.meets_rule else QUIET
        ax.plot([r.ci_low * 100, r.ci_high * 100], [y, y], color=color, lw=2, solid_capstyle='round')
        ax.plot(r.change * 100, y, 'o', ms=9, color=color, mec='white', mew=1.5)
    ax.axvline(0, color=MUTED, lw=1)
    ax.set_yticks(range(len(t)), [short(i) for i in t.issue])
    ax.set_xlabel('비중 변화 (2025년 − 2024년, %p)')
    ax.plot([], [], 'o-', color=BLUE, label='판정 기준 충족')
    ax.plot([], [], 'o-', color=QUIET, label='미충족')
    ax.legend(frameon=False, loc='lower right')
    bare(ax)
    finish(
        fig,
        out / 'm3_issue_mix.png',
        '판정 기준을 충족한 이슈는 결제 내역 분쟁과 계좌 해지뿐이다',
        '선: 기업 군집 부트스트랩 95% 구간. 건수가 가장 적은 이슈 3개는 생략.',
        1,
    )


def relief(src, out):
    """H3: 이슈별 금전적 구제 비율과 조정 비율."""
    t = pd.read_csv(src / 'h3_relief_by_issue.csv')
    t = t[t.complaints >= 300].sort_values('rate')
    fig, ax = plt.subplots(figsize=(9, 5.6))
    for y, r in enumerate(t.itertuples()):
        ax.plot([r.ci_low * 100, r.ci_high * 100], [y, y], color=BLUE, lw=2, solid_capstyle='round', zorder=2)
        ax.plot(r.rate * 100, y, 'o', ms=9, color=BLUE, mec='white', mew=1.5, zorder=3)
        ax.plot(r.adjusted_rate * 100, y, 'D', ms=8, color=ORANGE, mec='white', mew=1.5, zorder=4)
    ax.set_yticks(range(len(t)), [short(i) for i in t.issue])
    ax.set_xlabel('금전적 구제로 종결된 비율 (%)')
    ax.set_xlim(left=0)
    ax.plot([], [], 'o-', color=BLUE, label='실제 비율과 95% 구간')
    ax.plot([], [], 'D', color=ORANGE, ms=8, label='기업·연도·상품·채널 조정 비율')
    ax.legend(frameon=False, loc='lower right')
    bare(ax)
    finish(
        fig,
        out / 'm3_relief_rate.png',
        '수수료와 결제 분쟁은 구제율이 높고, 신용보고 이슈는 매우 낮다',
        '300건 이상 이슈. 구제 여부는 기업이 스스로 분류한 값이다.',
        1,
    )


def alerts(src, out):
    """H4: 대표 이슈 3개의 주간 민원, 상한, 경보."""
    t = pd.read_csv(src / 'h4_series.csv', parse_dates=['week'])
    names = [
        'Problem with a purchase shown on your statement',
        'Fees or interest',
        'Incorrect information on your report',
    ]
    fig, axes = plt.subplots(3, 1, figsize=(9, 7.6), sharex=True)
    for ax, name in zip(axes, names):
        d = t[t.issue == name]
        ax.plot(d.week, d.nb_limit, color=MUTED, lw=1.5, ls=(0, (6, 4)), label='음이항 99% 상한')
        ax.plot(d.week, d.complaints, color=BLUE, lw=2, label='주간 민원')
        hit = d[(d.complaints > d.nb_limit) & (d.week > '2024-12-29')]
        ax.plot(hit.week, hit.complaints, 'o', ms=9, color=ORANGE, mec='white', mew=1.5, label='경보')
        ax.axvline(pd.Timestamp('2024-12-30'), color=GRID, lw=1.5)
        ax.set_title(f'{name}: 2025년 경보 {len(hit)}회', loc='left', fontsize=10, color=INK)
        ax.set_ylim(bottom=0)
        bare(ax, 'y')
    axes[0].text(
        pd.Timestamp('2025-01-06'),
        axes[0].get_ylim()[1] * 0.06,
        '평가 구간 (2025년)',
        fontsize=8,
        color=MUTED,
    )
    axes[0].legend(frameon=False, ncol=3, loc='upper left', fontsize=9)
    finish(
        fig,
        out / 'm3_weekly_alerts.png',
        '경보의 절반 이상이 2025년 1월 전후 5주에 몰려 있다',
        '제목은 분석한 이슈 10개 전체의 경보 24회 중 13회 기준이며, 그림은 그중 3개 이슈다.\n상한은 직전 8주 평균과 2024년 산포로 계산했다. 경보는 확인된 사건이 아니라 검토 후보다.',
        1,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--src', default='outputs/m3', type=Path)
    p.add_argument('--out', default='docs/figures', type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for draw in (issue_mix, relief, alerts):
        draw(a.src, a.out)


if __name__ == '__main__':
    main()
