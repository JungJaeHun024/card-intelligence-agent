"""Load official CFPB CSVs into SQLite and create descriptive SQL outputs. Extraction is in snapshot.py."""
import argparse, csv, hashlib, json, sqlite3
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('Complaint ID','Date received','Product','Issue','Sub-issue','Company','Company response to consumer','Timely response?','State')
# Loaded when present; the original nine columns stay the only required ones.
OPTIONAL = ('Sub-product','Submitted via','Date sent to company')
COLUMNS = ('complaint_id','received_date','product','issue','sub_issue','company','response','timely','state','sub_product','submitted_via','sent_date')
UPSERT = (f"INSERT INTO complaints({','.join(COLUMNS)},source_sha256) VALUES ({','.join('?'*(len(COLUMNS)+1))}) ON CONFLICT(complaint_id) DO UPDATE SET "
          + ','.join(f'{c}=excluded.{c}' for c in COLUMNS[1:]+('source_sha256',)))

def clean(x):
    # Filtered exports write missing values as the text None; the bulk file leaves them empty.
    x=(x or '').strip()
    return None if x in ('','None') else x

def parse_day(x):
    # Filtered exports use 2024-01-01T01:53:02.000Z, the bulk file 2024-01-01. Keep the published
    # calendar day without shifting time zones.
    x=clean(x)
    if x and x[10:11] not in ('','T'): raise ValueError(x)
    return date.fromisoformat(x[:10]) if x else None

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()

def connect(path):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    db.row_factory=sqlite3.Row
    db.executescript((ROOT/'sql/schema.sql').read_text())
    return db

def _load_file(db, csv_path, start, end, source_kind, strict):
    source=digest(csv_path)
    counts=dict(rows_read=0,accepted=0,excluded=0,invalid=0,inserted=0,changed=0,unchanged=0)
    with open(csv_path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not set(FIELDS+(OPTIONAL if strict else ())).issubset(reader.fieldnames or []): raise ValueError('Missing expected CFPB CSV headers')
        for row in reader:
            counts['rows_read']+=1
            if clean(row['Product'])!='Credit card': counts['excluded']+=1; continue
            try:
                day=parse_day(row['Date received']); sent=parse_day(row.get('Date sent to company'))
                cid=clean(row['Complaint ID']); timely=clean(row['Timely response?'])
                if not day or not cid or not cid.isdigit() or timely not in ('Yes','No',None): raise ValueError()
            except (ValueError,TypeError): counts['invalid']+=1; continue
            if not start<=day<=end: counts['excluded']+=1; continue
            values=(cid,day.isoformat(),'Credit card',clean(row['Issue']),clean(row['Sub-issue']),clean(row['Company']),clean(row['Company response to consumer']),timely,clean(row['State']),
                    clean(row.get('Sub-product')),clean(row.get('Submitted via')),sent.isoformat() if sent else None)
            old=db.execute(f"SELECT {','.join(COLUMNS)} FROM complaints WHERE complaint_id=?",(cid,)).fetchone()
            counts['accepted']+=1
            if old is not None and tuple(old)==values: counts['unchanged']+=1; continue
            counts['inserted' if old is None else 'changed']+=1
            db.execute(UPSERT,values+(source,))
    if counts['invalid'] and (strict or not counts['accepted']):
        raise ValueError(f"{counts['invalid']} of {counts['rows_read']} rows are invalid in {Path(csv_path).name}; nothing was loaded")
    db.execute('INSERT INTO imports(source_sha256,source_name,source_kind,filter_start,filter_end,rows_read,accepted,excluded,invalid,inserted,changed,unchanged) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(source,Path(csv_path).name,source_kind,start.isoformat(),end.isoformat(),*counts.values()))
    return counts

def _check_kind(db, source_kind):
    previous={r[0] for r in db.execute('SELECT DISTINCT source_kind FROM imports')}
    if previous and previous!={source_kind}: raise ValueError('Never mix data of different source kinds in one DB')

def ingest(db_path, csv_path, start='2024-01-01', end='2025-12-31', source_kind='cfpb_export_user_supplied'):
    start,end=date.fromisoformat(start),date.fromisoformat(end)
    if start>end: raise ValueError('start > end')
    db=connect(db_path)
    try:
        with db:
            _check_kind(db,source_kind)
            return _load_file(db,csv_path,start,end,source_kind,strict=False)
    finally: db.close()

def ingest_snapshot(db_path, snapshot, source_kind='cfpb_bulk_file'):
    """Load a snapshot.py extract in one transaction: all of it or none of it."""
    snapshot=Path(snapshot); m=json.loads((snapshot/'manifest.json').read_text(encoding='utf-8'))
    if digest(snapshot/m['file'])!=m['sha256']: raise ValueError(f"Hash mismatch: {m['file']}")
    db=connect(db_path)
    try:
        with db:
            _check_kind(db,source_kind)
            counts=_load_file(db,snapshot/m['file'],date.fromisoformat(m['start']),date.fromisoformat(m['end']),source_kind,strict=True)
            if counts['accepted']!=m['rows']: raise ValueError(f"Accepted {counts['accepted']} of {m['rows']} rows")
            stored=db.execute('SELECT count(*) FROM complaints').fetchone()[0]
            # Rows CFPB has since withdrawn (or another period) stay in the DB, so coverage is not verified then.
            verified=m['coverage_verified'] and stored==m['rows']
            db.execute('INSERT INTO snapshots(name,source_url,retrieved_at,published_at,source_sha256,start,end,api_count,db_rows,coverage_verified) VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (snapshot.name,m['source_url'],m['retrieved_at'],m['published_at'],m['sha256'],m['start'],m['end'],m['api_count'],stored,int(verified)))
        return dict(counts,db_rows=stored,api_count=m['api_count'],coverage_verified=verified)
    finally: db.close()

def summarize(db_path, out):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    db=connect(db_path)
    try:
        provenance=[dict(r) for r in db.execute('SELECT * FROM imports ORDER BY id')]
        if not provenance: raise ValueError('Import data first')
        metrics=dict(db.execute('SELECT count(*) AS complaints, min(received_date) AS min_date, max(received_date) AS max_date, sum(CASE WHEN timely IS NOT NULL THEN 1 ELSE 0 END) AS known_response, sum(CASE WHEN timely=\'Yes\' THEN 1 ELSE 0 END) AS timely_count FROM complaints').fetchone())
        n=metrics['known_response'] or 0; k=metrics['timely_count'] or 0
        metrics['timely_share']=k/n if n else None
        metrics['source_kind']=provenance[-1]['source_kind']; snap=db.execute('SELECT * FROM snapshots ORDER BY id DESC LIMIT 1').fetchone()
        verified=bool(snap and snap['coverage_verified'] and snap['db_rows']==metrics['complaints'])
        metrics['coverage_verified']=verified; metrics['snapshot']=dict(snap) if snap else None
        metrics['warning']=('' if verified else 'Imported subset; coverage not verified. ')+'Complaint counts are not complaint incidence rates.'
        rows=[dict(r) for r in db.execute('SELECT m.*, complaints*1.0/SUM(complaints) OVER(PARTITION BY month) AS issue_share, CASE WHEN known_response>0 THEN timely_count*1.0/known_response END AS timely_share FROM monthly_issue m ORDER BY month,complaints DESC,issue')]
        with open(out/'monthly_issue.csv','w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['month','issue','complaints','known_response','timely_count','issue_share','timely_share']); w.writeheader();w.writerows(rows)
        (out/'summary.json').write_text(json.dumps({'metrics':metrics,'imports':provenance},ensure_ascii=False,indent=2),encoding='utf-8')
        return metrics
    finally: db.close()

def main():
    p=argparse.ArgumentParser();p.add_argument('--db',default='data/complaints.db');sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('import-csv');q.add_argument('file');q.add_argument('--start',default='2024-01-01');q.add_argument('--end',default='2025-12-31')
    q=sub.add_parser('import-snapshot');q.add_argument('folder')
    q=sub.add_parser('summarize');q.add_argument('--out',default='outputs')
    a=p.parse_args()
    if a.command=='import-csv': result=ingest(a.db,a.file,a.start,a.end)
    elif a.command=='import-snapshot': result=ingest_snapshot(a.db,a.folder)
    else: result=summarize(a.db,a.out)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__': main()
