"""CFPB 전체 파일에서 정해진 기간의 신용카드 민원만 추출한다.

https://files.consumerfinance.gov/ccdb/complaints.csv.zip 을 직접 내려받은 뒤 실행한다.
자동 다운로드는 없다. 2026-12-28에 CFPB 서버가 이 프로젝트의 요청을 HTTP 403으로 거부했고, 필터 CSV는
100,000행까지만 받을 수 있어 2024~2025년 전체를 담지 못한다.
"""

import argparse, csv, hashlib, json, os, zipfile, zlib
from datetime import date, datetime, timezone
from pathlib import Path

SOURCE_URL = 'https://files.consumerfinance.gov/ccdb/complaints.csv.zip'
MEMBER = 'complaints.csv'
PRODUCT = 'Credit card'
# 2026-12-28에 확인한 헤더. 하나라도 다르면 형식이 바뀐 것으로 보고 멈춘다.
HEADER = [
    'Date received',
    'Product',
    'Sub-product',
    'Issue',
    'Sub-issue',
    'Company public response',
    'Company',
    'State',
    'ZIP code',
    'Tags',
    'Submitted via',
    'Date sent to company',
    'Company response to consumer',
    'Timely response?',
    'Complaint ID',
]


class SnapshotError(RuntimeError):
    """원천 파일이 약속한 형식과 다르다."""


def sha256(path):
    """파일의 SHA-256."""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def utc(timestamp):
    """유닉스 시각을 UTC ISO 문자열로 바꾼다."""
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec='seconds')


def filter_lines(source, target, start, end):
    """헤더와 조건에 맞는 줄을 바이트 그대로 복사한다. (읽은 줄 수, 복사한 줄 수)를 돌려준다.

    전체 파일은 한 줄에 한 건이고 따옴표 없는 ISO 날짜로 시작한다. 그래서 2천만 행을 CSV로 해석하지 않고
    바이트만 비교한다. 이 전제에 어긋나는 줄이 나오면 오류로 멈춘다.
    """
    header = source.readline()
    if next(csv.reader([header.decode('utf-8-sig')])) != HEADER:
        raise SnapshotError(f'Schema drift: {header[:300]!r}')
    target.write(header)
    marker = f',{PRODUCT},'.encode()
    stop = 10 + len(marker)
    low, high = start.isoformat().encode(), end.isoformat().encode()
    scanned = copied = 0
    for line in source:
        scanned += 1
        if line[4:5] != b'-' or line[7:8] != b'-' or line[10:11] != b',':
            raise SnapshotError(f'Record {scanned} does not start with an ISO date')
        if line[10:stop] == marker and low <= line[:10] <= high:
            target.write(line)
            copied += 1
    return scanned, copied


def count_valid(path):
    """추출본을 CSV로 다시 읽어 모든 행이 15개 필드이고 민원 ID가 겹치지 않는지 확인한다."""
    ids, rows = set(), 0
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            rows += 1
            if len(row) != len(HEADER):
                raise SnapshotError(f'Row {rows} has {len(row)} fields')
            ids.add(row[-1])
    if len(ids) != rows:
        raise SnapshotError(f'{rows - len(ids)} duplicate complaint IDs')
    return rows


def extract(zip_path, out_root, start, end, api_count=None):
    """추출 CSV와 manifest.json을 out_root/<수신 시각>/에 저장하고 (폴더, manifest)를 돌려준다.

    api_count는 CFPB 검색 화면이나 API가 같은 조건에서 보여 준 총건수다. 없어도 추출은 되지만 완전성은
    '미확인'으로 남는다.
    """
    if start > end:
        raise ValueError('start > end')
    zip_path = Path(zip_path)
    retrieved = os.path.getmtime(zip_path)
    out = Path(out_root) / datetime.fromtimestamp(retrieved, timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out.mkdir(parents=True, exist_ok=True)
    target = out / f'credit_card_{start}_{end}.csv'
    partial = target.with_suffix('.csv.part')
    try:
        with zipfile.ZipFile(zip_path) as archive:
            member = archive.getinfo(MEMBER)
            # 끝까지 읽으면 zipfile이 파일의 CRC도 확인한다.
            with archive.open(member) as source, open(partial, 'wb') as sink:
                scanned, copied = filter_lines(source, sink, start, end)
    except (zipfile.BadZipFile, zlib.error, EOFError, KeyError) as error:
        partial.unlink(missing_ok=True)
        raise SnapshotError(f'Damaged or partial download: {error}') from error
    except SnapshotError:
        partial.unlink(missing_ok=True)
        raise
    rows = count_valid(partial)
    if rows != copied:
        raise SnapshotError(f'{copied} lines copied but {rows} records parsed')
    partial.replace(target)
    manifest = {
        'source_url': SOURCE_URL,
        'retrieved_at': utc(retrieved),
        'published_at': datetime(*member.date_time).isoformat(),
        'zip_bytes': zip_path.stat().st_size,
        'zip_sha256': sha256(zip_path),
        'records_scanned': scanned,
        'product': PRODUCT,
        'start': start.isoformat(),
        'end': end.isoformat(),
        'file': target.name,
        'rows': rows,
        'sha256': sha256(target),
        'api_count': api_count,
        'coverage_verified': api_count == rows,
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return out, manifest


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('zip', help='complaints.csv.zip downloaded from ' + SOURCE_URL)
    parser.add_argument('--start', type=date.fromisoformat, default=date(2024, 1, 1))
    parser.add_argument('--end', type=date.fromisoformat, default=date(2025, 12, 31), help='inclusive')
    parser.add_argument('--api-count', type=int, help='total shown by the CFPB search for the same filter')
    parser.add_argument('--out', default='data/raw')
    args = parser.parse_args()
    out, manifest = extract(args.zip, args.out, args.start, args.end, args.api_count)
    print(out)
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
