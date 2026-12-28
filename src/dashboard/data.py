"""Read-only data access for the dashboard. Every live number comes from sql/dashboard.sql."""
import csv, io, json, sqlite3, zipfile
from calendar import monthrange
from pathlib import Path
from src.pipeline import ROOT
from src.quality import named_queries

QUERIES = named_queries((ROOT / 'sql/dashboard.sql').read_text(encoding='utf-8'))


class DataMissing(RuntimeError):
    """A file this page needs has not been produced yet. The message says how to produce it."""


class Store:
    def __init__(self, db='data/complaints.db', outputs='outputs', legacy='legacy'):
        self.db, self.outputs, self.legacy = Path(db), Path(outputs), Path(legacy)

    def query(self, name, **params):
        if not self.db.exists():
            raise DataMissing('데이터베이스가 없습니다. README의 순서대로 src.pipeline import-snapshot을 먼저 실행하세요.')
        db = sqlite3.connect(f'{self.db.resolve().as_uri()}?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute(QUERIES[name], params)]
        finally:
            db.close()

    def table(self, relative, command):
        path = self.outputs / relative
        if not path.exists():
            raise DataMissing(f'{path.name} 파일이 없습니다. {command}을(를) 먼저 실행하세요.')
        with open(path, encoding='utf-8', newline='') as f:
            return [{k: number(v) for k, v in r.items()} for r in csv.DictReader(f)]

    def m3_results(self):
        path = self.outputs / 'm3/results.json'
        if not path.exists():
            raise DataMissing('통계분석 결과가 없습니다. python -m src.analysis를 먼저 실행하세요.')
        return json.loads(path.read_text(encoding='utf-8'))

    def agent_evaluation(self):
        """Latest rule-baseline run, or None when it has not been run."""
        return _read_json(self.outputs / 'm6/rule_baseline.json')

    def evaluation(self, version):
        """Automatic-check records of the earlier synthetic-card agent, read from the untouched archive."""
        path = self.legacy / f'{version}_live.zip'
        if not path.exists():
            raise DataMissing(f'{path.name} 보관 파일이 없습니다.')
        with zipfile.ZipFile(path) as z:
            meta = json.loads(z.read('evaluation.json').decode('utf-8'))
            rows = list(csv.DictReader(io.StringIO(z.read('evaluation.csv').decode('utf-8-sig'))))
        return {k: meta.get(k) for k in ('mode', 'model', 'retrieval')}, rows


def _read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def number(text):
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def period(first_month, last_month):
    year, month = map(int, last_month.split('-'))
    return f'{first_month}-01', f'{last_month}-{monthrange(year, month)[1]:02d}'


def year_before(first_month, last_month):
    shift = lambda m: f'{int(m[:4]) - 1}{m[4:]}'
    return shift(first_month), shift(last_month)
