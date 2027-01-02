"""분석 화면이 쓰는 읽기 전용 데이터 접근. 필터에 따라 바뀌는 수치는 모두 sql/dashboard.sql에서 나온다."""

import csv, io, json, sqlite3, zipfile
from calendar import monthrange
from pathlib import Path
from src.pipeline import ROOT
from src.quality import named_queries

QUERIES = named_queries((ROOT / 'sql/dashboard.sql').read_text(encoding='utf-8'))


class DataMissing(RuntimeError):
    """화면에 필요한 파일이 아직 없다. 메시지에 만드는 방법을 적는다."""


class Store:
    """DB, 분석 결과 파일, 이전 Agent의 보관 기록을 읽는다. 쓰기 기능은 없다."""

    def __init__(self, db='data/complaints.db', outputs='outputs', legacy='legacy'):
        self.db, self.outputs, self.legacy = Path(db), Path(outputs), Path(legacy)

    def query(self, name, **params):
        """sql/dashboard.sql의 쿼리 하나를 이름으로 실행한다. DB는 읽기 전용으로 연다."""
        if not self.db.exists():
            raise DataMissing(
                '데이터베이스가 없습니다. README의 순서대로 src.pipeline import-snapshot을 먼저 실행하세요.'
            )
        db = sqlite3.connect(f'{self.db.resolve().as_uri()}?mode=ro', uri=True)
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute(QUERIES[name], params)]
        finally:
            db.close()

    def table(self, relative, command):
        """분석이 만든 CSV를 읽는다. 없으면 먼저 실행할 명령을 알려 준다."""
        path = self.outputs / relative
        if not path.exists():
            raise DataMissing(f'{path.name} 파일이 없습니다. {command}을(를) 먼저 실행하세요.')
        with open(path, encoding='utf-8', newline='') as f:
            return [{k: number(v) for k, v in r.items()} for r in csv.DictReader(f)]

    def m3_results(self):
        """H1~H4 판정이 담긴 results.json."""
        path = self.outputs / 'm3/results.json'
        if not path.exists():
            raise DataMissing('통계분석 결과가 없습니다. python -m src.analysis를 먼저 실행하세요.')
        return json.loads(path.read_text(encoding='utf-8'))

    def agent_evaluation(self):
        """규칙 기반 방식의 최근 채점 결과. 아직 실행하지 않았으면 None."""
        return _read_json(self.outputs / 'm6/rule_baseline.json')

    def evaluation(self, version):
        """이전 카드 상담 Agent(가상 카드 데이터)의 채점 기록. 보관한 ZIP을 풀지 않고 읽는다."""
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
    """CSV 문자열을 정수, 실수 순서로 바꿔 보고 안 되면 그대로 둔다."""
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def period(first_month, last_month):
    """시작 월과 종료 월을 첫날과 마지막 날로 바꾼다."""
    year, month = map(int, last_month.split('-'))
    return f'{first_month}-01', f'{last_month}-{monthrange(year, month)[1]:02d}'


def year_before(first_month, last_month):
    """같은 달들의 한 해 전."""
    shift = lambda m: f'{int(m[:4]) - 1}{m[4:]}'
    return shift(first_month), shift(last_month)
