"""Draw the conditions of the second batch of test questions with a fixed seed: python eval/draw_batch2.py

Only issue, product and period are random. The kinds of question and the wording were written by an AI.
"""
import random, sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUARTERS = [(f'{y}-{m:02d}', f'{y}-{m + 2:02d}') for y in (2024, 2025) for m in (1, 4, 7, 10)]


def draw():
    db = sqlite3.connect(ROOT / 'data/complaints.db')
    issues = [r[0] for r in db.execute('SELECT issue FROM complaints GROUP BY 1 HAVING count(*) >= 1000 ORDER BY 1')]
    products = [r[0] for r in db.execute('SELECT sub_product FROM complaints GROUP BY 1 HAVING count(*) >= 1000 ORDER BY 1')]
    db.close()
    r = random.Random(20261228)
    picked = r.sample(issues, 5)
    return dict(count=(picked[0], r.choice(QUARTERS)), compare=(picked[1], r.choice(products), r.choice([q for q in QUARTERS if q[0] >= '2025'])),
                relief=(picked[2], r.choice(['2024', '2025'])), rank=(r.choice(products), r.choice(QUARTERS)), weekly=(picked[3], r.choice(QUARTERS)), year_gap=(picked[4],))


if __name__ == '__main__':
    for kind, conditions in draw().items():
        print(kind, conditions)
