"""Check native workbook structure, packaged data."""
from cwtwb.validator import validate_against_schema
from lxml import etree
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
OUT = CASE / 'outputs'
PACKAGE = OUT / 'replicated-workbook.twbx'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify():
    lock = json.loads((CASE / 'inputs/source-lock.json').read_bytes())
    source, aux = lock['extracted_data']
    assert digest(CASE/aux['file']) == aux['sha256']
    path = CASE / source['file']
    assert digest(path) == source['sha256']
    with TemporaryDirectory(dir=OUT) as tmp, ZipFile(PACKAGE) as z:
        root = ET.fromstring(z.read('replicated-workbook.twb'))
        assert not root.findall('.//add-in') and not root.findall('.//mark[@class="VizExtension"]')
        schema = validate_against_schema(etree.fromstring(z.read('replicated-workbook.twb')))
        print(schema.to_text())
        assert schema.schema_available and not schema.errors, schema.to_text()
        assert root.find('dashboards/dashboard') is not None
        assert root.find('.//zone[@type-v2="paramctrl"]') is not None
        assert root.find('.//customized-tooltip') is not None
        from io import BytesIO
        from openpyxl import load_workbook
        from collections import defaultdict
        headers='Rk Player Team Pos Comp Att Pct Att/G Yds Avg Yds/G TD Int 1st 1st% Lng 20+ 40+ Sck Rate'.split()
        years=[str(i) for i in range(2006,2017)]
        conn=root.find('.//connection[@class="excel-direct"]')
        assert conn.get('filename')=='seasons.xlsx' and not conn.get('directory')
        active=root.find('datasources/datasource/connection/relation[@type="union"]')
        mirror=root.find('datasources/datasource/object-graph/objects/object/properties/relation[@type="union"]')
        assert active is not None and mirror is not None
        for union in (active,mirror):
            assert union.get('all')=='true'
            assert [x.get('name') for x in union.findall('columns/column')]==headers+['Sheet','Table Name']
            assert [x.get('name') for x in union.findall('relation')]==years
            for year,tab in zip(years,union.findall('relation')):
                assert tab.get('type')=='table' and tab.get('table')==f"['{year}$']"
                assert [x.get('name') for x in tab.findall('columns/column')]==headers
        formulas={col.get('caption'):col.find('calculation').get('formula') for col in root.findall('datasources/datasource/column') if col.find('calculation') is not None}
        assert all(s in formulas['Eligible'] for s in ('COUNTD([Sheet])','SUM([Yds])','>= 3','>= 2000'))
        for calc in ('Seasons Played','Cumulative Passing Yards'):
            assert formulas[calc].count('FIXED [Player]')==11
            assert all(f'[Sheet] >= "{y}"' in formulas[calc] and f'[Sheet] = "{y}"' in formulas[calc] for y in years)
        assert all(s in formulas['Final'] for s in ('MAX([Sheet])','SUM([Yds])'))
        assert root.find('.//worksheet[@name="Career paths"]/table/view/filter') is not None
        book=load_workbook(BytesIO(z.read('seasons.xlsx')),read_only=True,data_only=True)
        assert book.sheetnames==years
        by_player=defaultdict(list)
        rows={}
        for year in years:
            data=list(book[year].values)
            assert list(data[0])==headers
            assert len(data)==1+({'2015':73,'2016':69}.get(year,50))
            for values in data[1:]:
                r=dict(zip(headers,values))
                key=(year,r['Player'],r['Team'],r['Pos'])
                assert key not in rows
                rows[key]=r
                by_player[r['Player']].append((year,r['Yds']))
        book.close()
        assert len(rows)==592
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as raw, Connection(hp.endpoint, str(CASE/aux['file'])) as aux_db:
                metric_rows=raw.execute_list_query('SELECT * FROM "Extract"."Extract"')
                assert len(metric_rows)==8880
                for metric,value,player,pos,year,team in metric_rows:
                    assert rows[year,player,team,pos][metric]==value
                fields=','.join('"'+n+'"' for n in headers)
                for year,*values in aux_db.execute_list_query(f'SELECT "Sheet",{fields} FROM "Extract"."Extract"'):
                    r=dict(zip(headers,values))
                    assert rows.pop((str(year),r['Player'],r['Team'],r['Pos']))==r
                assert not rows
                actual=[]
                for player,seasons in sorted(by_player.items()):
                    total=sum(yds for _,yds in seasons)
                    n=len(seasons)
                    if n<3 or total<2000:
                        continue
                    for i,(year,yds) in enumerate(seasons,1):
                        running=sum(v for y,v in seasons if y<=year)
                        actual.append([player,year,i,yds,running,total if i==n else None,n])
                business(root,raw,actual)
    print('native-model passed, 11 annual sheets, 592 records, 8880 pivot values checked')

def business(root, raw, actual):
    expected = raw.execute_list_query('''WITH seasons AS (
        SELECT "Player", "Sheet", SUM("Pivot Field Values") AS yards FROM "Extract"."Extract"
        WHERE "Pivot Field Names"='Yds' GROUP BY 1,2), careers AS (
        SELECT *, ROW_NUMBER() OVER w AS n, SUM(yards) OVER w AS running,
        COUNT(*) OVER (PARTITION BY "Player") AS games, SUM(yards) OVER (PARTITION BY "Player") AS total
        FROM seasons WINDOW w AS (PARTITION BY "Player" ORDER BY "Sheet"))
        SELECT "Player", "Sheet", n, yards, running, CASE WHEN n=games THEN total END, games
        FROM careers WHERE games>=3 AND total>=2000 ORDER BY 1,2''')
    assert len(actual)==470
    assert sorted(actual)==sorted(expected)
    players = {r[0] for r in expected}
    assert len(root.findall('datasources/datasource[@name="Parameters"]/column')) == 1
    param = root.find('datasources/datasource[@name="Parameters"]/column')
    assert {json.loads(n.get('value')) for n in param.findall('members/member')} == players
    assert json.loads(param.get('value')) == 'Kirk Cousins'
    assert {m.get('class') for m in root.findall('.//mark')} >= {'Line','Circle','Text'}
    final=root.find('.//datasource/column[@caption="Final"]').get('name')
    end=root.find('.//datasource/column[@caption="Endpoint"]/calculation').get('formula')
    assert final in end and 'Parameters' in end
    print(len(players), len(actual), [r for r in actual if r[-2] and r[0] in ('Kirk Cousins','Drew Brees','Tom Brady')])


if __name__ == "__main__":
    verify()
