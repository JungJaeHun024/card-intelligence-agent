"""추출본의 필드별 결측을 조사하고, DB와 대조하고, sql/phase1.sql의 점검 결과를 CSV로 저장한다."""

import argparse, csv, json, re, sqlite3, sys
from pathlib import Path
from src.pipeline import ROOT


def named_queries(text):
    """SQL 파일을 '-- name: 이름' 표시마다 나눠 {이름: SQL}로 돌려준다."""
    parts = re.split(r'^-- name: (\w+)\s*$', text, flags=re.M)
    return dict(zip(parts[1::2], (p.strip() for p in parts[2::2])))


def load_raw(db, path):
    """추출본을 가공하지 않은 문자열 그대로 임시 테이블 raw에 올린다."""
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        header = next(reader)
        columns = ','.join(f'"{c}" TEXT' for c in header)
        db.execute(f'CREATE TEMP TABLE raw ({columns})')
        db.executemany(f"INSERT INTO raw VALUES ({','.join('?' * len(header))})", reader)
    return header


def observed_type(db, column):
    """결측이 아닌 모든 값에 맞는 가장 좁은 타입: date, digits, text."""
    tests = [('date', f"date(\"{column}\") IS NOT \"{column}\""), ('digits', f"\"{column}\" GLOB '*[^0-9]*'")]
    for name, bad in tests:
        if not db.execute(f'SELECT count(*) FROM raw WHERE "{column}"<>\'\' AND {bad}').fetchone()[0]:
            return name
    return 'text'


def field_profile(db, header):
    """필드마다 타입, 결측률(전체·연도별), 고유값 수, 최대 길이를 구한다."""
    total = db.execute('SELECT count(*) FROM raw').fetchone()[0]
    rows = []
    for c in header:
        missing, distinct, longest, m24, m25 = db.execute(
            f'SELECT sum("{c}"=\'\'), count(DISTINCT nullif("{c}",\'\')), max(length("{c}")),'
            f' round(avg(CASE WHEN "Date received"<\'2025\' THEN "{c}"=\'\' END),5), round(avg(CASE WHEN "Date received">=\'2025\' THEN "{c}"=\'\' END),5) FROM raw'
        ).fetchone()
        rows.append(
            dict(
                field=c,
                observed_type=observed_type(db, c),
                missing=missing,
                missing_share=round(missing / total, 5),
                missing_share_2024=m24,
                missing_share_2025=m25,
                distinct_values=distinct,
                max_length=longest,
            )
        )
    return rows


def write_csv(path, rows, fields):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def run(db_path, snapshot, out):
    """점검을 모두 실행해 CSV로 저장하고 {점검 이름: 위반 건수}를 돌려준다. DB는 읽기 전용으로 연다."""
    snapshot, out = Path(snapshot), Path(out)
    manifest = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f'{Path(db_path).resolve().as_uri()}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        header = load_raw(db, snapshot / manifest['file'])
        profile = field_profile(db, header)
        write_csv(out / 'field_profile.csv', profile, list(profile[0]))
        checks = {}
        for name, sql in named_queries((ROOT / 'sql/phase1.sql').read_text(encoding='utf-8')).items():
            cursor = db.execute(sql)
            rows = [dict(r) for r in cursor]
            write_csv(out / f'{name}.csv', rows, [d[0] for d in cursor.description])
            if name == 'checks':
                checks = {r['check_name']: r['failures'] for r in rows}
    finally:
        db.close()
    return checks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('snapshot')
    p.add_argument('--db', default='data/complaints.db')
    p.add_argument('--out', default='outputs/phase1')
    a = p.parse_args()
    checks = run(a.db, a.snapshot, a.out)
    for name, failures in checks.items():
        print(f"{'ok  ' if not failures else 'FAIL'} {failures:>7}  {name}")
    sys.exit(any(checks.values()))


if __name__ == '__main__':
    main()
