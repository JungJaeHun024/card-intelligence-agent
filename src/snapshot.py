"""Extract a closed-period credit-card cohort from the official CFPB bulk file.

Download https://files.consumerfinance.gov/ccdb/complaints.csv.zip yourself, then run this on it.
There is no downloader here: on 2026-12-28 the CFPB CDN answered this project's own client with
HTTP 403, and filtered CSV exports are limited to 100,000 rows, which is fewer than 2024-2025 holds.
"""
import argparse, csv, hashlib, json, os, zipfile, zlib
from datetime import date, datetime, timezone
from pathlib import Path

SOURCE_URL = 'https://files.consumerfinance.gov/ccdb/complaints.csv.zip'
MEMBER = 'complaints.csv'
PRODUCT = 'Credit card'
# Exact header observed on 2026-12-28. Any difference is schema drift and stops extraction.
HEADER = ['Date received', 'Product', 'Sub-product', 'Issue', 'Sub-issue', 'Company public response',
          'Company', 'State', 'ZIP code', 'Tags', 'Submitted via', 'Date sent to company',
          'Company response to consumer', 'Timely response?', 'Complaint ID']


class SnapshotError(RuntimeError):
    """The source file does not match the data contract."""


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec='seconds')


def filter_lines(source, target, start, end):
    """Copy the header and matching records byte for byte. Returns (records scanned, copied).

    The bulk file has one record per line starting with an unquoted ISO date, so the filter works
    on raw bytes instead of parsing 20 million rows. Lines breaking that assumption are errors.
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
    """Parse the extract with a real CSV reader; every row needs 15 fields and a unique ID."""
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
    """Write out_root/<retrieval time>/{cohort CSV, manifest.json} and return that folder.

    api_count is the total the CFPB search page or API shows for the same filter. Without it the
    extract is usable but its coverage stays unverified.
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
            # Reading to the end also makes zipfile verify the member's CRC.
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
        'source_url': SOURCE_URL, 'retrieved_at': utc(retrieved), 'published_at': datetime(*member.date_time).isoformat(),
        'zip_bytes': zip_path.stat().st_size, 'zip_sha256': sha256(zip_path), 'records_scanned': scanned,
        'product': PRODUCT, 'start': start.isoformat(), 'end': end.isoformat(),
        'file': target.name, 'rows': rows, 'sha256': sha256(target),
        'api_count': api_count, 'coverage_verified': api_count == rows}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return out, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
