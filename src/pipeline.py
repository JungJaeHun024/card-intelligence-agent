"""CFPB 공식 CSV를 SQLite에 적재하고 기초 집계를 만든다. 원천 ZIP에서 추출하는 일은 snapshot.py가 맡는다.

import-snapshot  snapshot.py가 만든 추출본을 적재한다(기본 경로).
import-csv       검색 화면에서 내려받은 필터 CSV를 적재한다.
summarize        월별·이슈별 집계와 적재 이력을 파일로 내보낸다.
"""

import argparse, csv, hashlib, json, sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = (
    'Complaint ID',
    'Date received',
    'Product',
    'Issue',
    'Sub-issue',
    'Company',
    'Company response to consumer',
    'Timely response?',
    'State',
)
# 있으면 적재한다. 꼭 있어야 하는 열은 위의 9개뿐이다.
OPTIONAL = ('Sub-product', 'Submitted via', 'Date sent to company')
COLUMNS = (
    'complaint_id',
    'received_date',
    'product',
    'issue',
    'sub_issue',
    'company',
    'response',
    'timely',
    'state',
    'sub_product',
    'submitted_via',
    'sent_date',
)
UPSERT = (
    f"INSERT INTO complaints({','.join(COLUMNS)},source_sha256) VALUES ({','.join('?' * (len(COLUMNS) + 1))}) ON CONFLICT(complaint_id) DO UPDATE SET "
    + ','.join(f'{c}=excluded.{c}' for c in COLUMNS[1:] + ('source_sha256',))
)


def clean(x):
    """앞뒤 공백을 없애고, 빈칸과 문자열 'None'을 결측(None)으로 통일한다."""
    # 결측을 필터 CSV는 문자열 None으로, 전체 파일은 빈칸으로 적는다.
    x = (x or '').strip()
    return None if x in ('', 'None') else x


def parse_day(x):
    """접수일을 date로 바꾼다. 결측이면 None, 알 수 없는 형식이면 ValueError."""
    # 필터 CSV는 2024-01-01T01:53:02.000Z, 전체 파일은 2024-01-01 형식이다.
    # 시간대를 바꾸지 않고 공개된 날짜를 그대로 쓴다.
    x = clean(x)
    if x and x[10:11] not in ('', 'T'):
        raise ValueError(x)
    return date.fromisoformat(x[:10]) if x else None


def digest(path):
    """파일의 SHA-256. 어떤 원천으로 적재했는지 확인하는 데 쓴다."""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def connect(path):
    """DB를 열고 sql/schema.sql의 테이블이 없으면 만든다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript((ROOT / 'sql/schema.sql').read_text())
    return db


def _load_file(db, csv_path, start, end, source_kind, strict):
    """CSV 한 개를 검사하며 적재하고 처리 건수를 돌려준다.

    이미 있는 민원은 내용이 같으면 그대로 두고, 바뀌었으면 갱신한다. strict이면 무효 행이 하나만
    있어도 멈춘다. 아니면 유효 행이 하나도 없을 때 멈춘다.
    """
    source = digest(csv_path)
    counts = dict(rows_read=0, accepted=0, excluded=0, invalid=0, inserted=0, changed=0, unchanged=0)
    with open(csv_path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not set(FIELDS + (OPTIONAL if strict else ())).issubset(reader.fieldnames or []):
            raise ValueError('Missing expected CFPB CSV headers')
        for row in reader:
            counts['rows_read'] += 1
            if clean(row['Product']) != 'Credit card':
                counts['excluded'] += 1
                continue
            try:
                day = parse_day(row['Date received'])
                sent = parse_day(row.get('Date sent to company'))
                cid = clean(row['Complaint ID'])
                timely = clean(row['Timely response?'])
                if not day or not cid or not cid.isdigit() or timely not in ('Yes', 'No', None):
                    raise ValueError()
            except (ValueError, TypeError):
                counts['invalid'] += 1
                continue
            if not start <= day <= end:
                counts['excluded'] += 1
                continue
            values = (
                cid,
                day.isoformat(),
                'Credit card',
                clean(row['Issue']),
                clean(row['Sub-issue']),
                clean(row['Company']),
                clean(row['Company response to consumer']),
                timely,
                clean(row['State']),
                clean(row.get('Sub-product')),
                clean(row.get('Submitted via')),
                sent.isoformat() if sent else None,
            )
            old = db.execute(
                f"SELECT {','.join(COLUMNS)} FROM complaints WHERE complaint_id=?", (cid,)
            ).fetchone()
            counts['accepted'] += 1
            if old is not None and tuple(old) == values:
                counts['unchanged'] += 1
                continue
            counts['inserted' if old is None else 'changed'] += 1
            db.execute(UPSERT, values + (source,))
    if counts['invalid'] and (strict or not counts['accepted']):
        raise ValueError(
            f"{counts['invalid']} of {counts['rows_read']} rows are invalid in {Path(csv_path).name}; nothing was loaded"
        )
    db.execute(
        'INSERT INTO imports(source_sha256,source_name,source_kind,filter_start,filter_end,rows_read,accepted,excluded,invalid,inserted,changed,unchanged) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
        (source, Path(csv_path).name, source_kind, start.isoformat(), end.isoformat(), *counts.values()),
    )
    return counts


def _check_kind(db, source_kind):
    """실제 데이터와 합성 데이터처럼 출처가 다른 자료를 한 DB에 섞지 못하게 한다."""
    previous = {r[0] for r in db.execute('SELECT DISTINCT source_kind FROM imports')}
    if previous and previous != {source_kind}:
        raise ValueError('Never mix data of different source kinds in one DB')


def ingest(db_path, csv_path, start='2024-01-01', end='2025-12-31', source_kind='cfpb_export_user_supplied'):
    """필터 CSV를 한 트랜잭션으로 적재한다."""
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    if start > end:
        raise ValueError('start > end')
    db = connect(db_path)
    try:
        with db:
            _check_kind(db, source_kind)
            return _load_file(db, csv_path, start, end, source_kind, strict=False)
    finally:
        db.close()


def ingest_snapshot(db_path, snapshot, source_kind='cfpb_bulk_file'):
    """추출본을 한 트랜잭션으로 적재한다. 전부 들어가거나 하나도 들어가지 않는다.

    추출 행 수, CFPB 건수, DB 행 수가 모두 같을 때만 coverage_verified가 참이 된다.
    """
    snapshot = Path(snapshot)
    m = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    if digest(snapshot / m['file']) != m['sha256']:
        raise ValueError(f"Hash mismatch: {m['file']}")
    db = connect(db_path)
    try:
        with db:
            _check_kind(db, source_kind)
            counts = _load_file(
                db,
                snapshot / m['file'],
                date.fromisoformat(m['start']),
                date.fromisoformat(m['end']),
                source_kind,
                strict=True,
            )
            if counts['accepted'] != m['rows']:
                raise ValueError(f"Accepted {counts['accepted']} of {m['rows']} rows")
            stored = db.execute('SELECT count(*) FROM complaints').fetchone()[0]
            # CFPB가 나중에 철회한 민원이나 다른 기간의 민원이 DB에 남아 있으면 완전성을 인정하지 않는다.
            verified = m['coverage_verified'] and stored == m['rows']
            db.execute(
                'INSERT INTO snapshots(name,source_url,retrieved_at,published_at,source_sha256,start,end,api_count,db_rows,coverage_verified) VALUES (?,?,?,?,?,?,?,?,?,?)',
                (
                    snapshot.name,
                    m['source_url'],
                    m['retrieved_at'],
                    m['published_at'],
                    m['sha256'],
                    m['start'],
                    m['end'],
                    m['api_count'],
                    stored,
                    int(verified),
                ),
            )
        return dict(counts, db_rows=stored, api_count=m['api_count'], coverage_verified=verified)
    finally:
        db.close()


def summarize(db_path, out):
    """월별·이슈별 집계(monthly_issue.csv)와 전체 요약(summary.json)을 저장한다."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    db = connect(db_path)
    try:
        provenance = [dict(r) for r in db.execute('SELECT * FROM imports ORDER BY id')]
        if not provenance:
            raise ValueError('Import data first')
        metrics = dict(
            db.execute(
                'SELECT count(*) AS complaints, min(received_date) AS min_date, max(received_date) AS max_date, sum(CASE WHEN timely IS NOT NULL THEN 1 ELSE 0 END) AS known_response, sum(CASE WHEN timely=\'Yes\' THEN 1 ELSE 0 END) AS timely_count FROM complaints'
            ).fetchone()
        )
        n = metrics['known_response'] or 0
        k = metrics['timely_count'] or 0
        metrics['timely_share'] = k / n if n else None
        metrics['source_kind'] = provenance[-1]['source_kind']
        snap = db.execute('SELECT * FROM snapshots ORDER BY id DESC LIMIT 1').fetchone()
        verified = bool(snap and snap['coverage_verified'] and snap['db_rows'] == metrics['complaints'])
        metrics['coverage_verified'] = verified
        metrics['snapshot'] = dict(snap) if snap else None
        metrics['warning'] = (
            '' if verified else 'Imported subset; coverage not verified. '
        ) + 'Complaint counts are not complaint incidence rates.'
        rows = [
            dict(r)
            for r in db.execute(
                'SELECT m.*, complaints*1.0/SUM(complaints) OVER(PARTITION BY month) AS issue_share, CASE WHEN known_response>0 THEN timely_count*1.0/known_response END AS timely_share FROM monthly_issue m ORDER BY month,complaints DESC,issue'
            )
        ]
        with open(out / 'monthly_issue.csv', 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(
                f,
                fieldnames=[
                    'month',
                    'issue',
                    'complaints',
                    'known_response',
                    'timely_count',
                    'issue_share',
                    'timely_share',
                ],
            )
            w.writeheader()
            w.writerows(rows)
        (out / 'summary.json').write_text(
            json.dumps({'metrics': metrics, 'imports': provenance}, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
        return metrics
    finally:
        db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--db', default='data/complaints.db')
    sub = p.add_subparsers(dest='command', required=True)
    q = sub.add_parser('import-csv')
    q.add_argument('file')
    q.add_argument('--start', default='2024-01-01')
    q.add_argument('--end', default='2025-12-31')
    q = sub.add_parser('import-snapshot')
    q.add_argument('folder')
    q = sub.add_parser('summarize')
    q.add_argument('--out', default='outputs')
    a = p.parse_args()
    if a.command == 'import-csv':
        result = ingest(a.db, a.file, a.start, a.end)
    elif a.command == 'import-snapshot':
        result = ingest_snapshot(a.db, a.folder)
    else:
        result = summarize(a.db, a.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
