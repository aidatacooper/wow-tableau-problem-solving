"""Independently rank the original numbers in Python and check the packaged dashboard."""
import csv
import hashlib
import io
import json
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
BOOK = HERE / 'outputs/replicated-workbook.twbx'
METRICS = ['WAR', 'HR', 'BA', 'OPS']


def verify():
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp, Connection(hp.endpoint,next((HERE/'inputs').glob('*.hyper'))) as c:
        data = c.execute_list_query('SELECT "Name", "WAR", "HR", "BA", "OPS" FROM "Extract"."Extract"')
    with ZipFile(BOOK) as archive:
        assert archive.testzip() is None
        xml = ET.fromstring(archive.read(next(n for n in archive.namelist() if n.endswith('.twb'))))
        connection = xml.find('.//named-connection/connection')
        assert connection.get('directory') == ''
        rows = list(csv.DictReader(io.StringIO(archive.read(connection.get('filename')).decode('utf-8-sig'))))
    # acceptance: all-player-ranks. Check every one of the 736 values and ranks.
    packed = {r['Name']:r for r in rows}
    assert len(rows)==len(packed)==len(data)==184
    samples = {k:{} for k in ['Ken Griffey Jr.', 'Babe Ruth','Ray Schalk']}
    for index, metric in enumerate(METRICS,1):
        ordered = sorted(data,key=lambda r:(-r[index],unicodedata.normalize('NFD',r[0].casefold())))
        for pos, record in enumerate(ordered,1):
            name = record[0]
            assert float(packed[name][metric])==record[index] and int(packed[name][metric+'Rank'])==pos,(metric,name)
            if name in samples:
                samples[name][metric]={'rank':pos,'value':record[index]}
                if metric!='WAR': samples[name][metric]['window']=[max(1,pos-5),min(len(ordered),pos+5)]
    # acceptance: dashboard-wiring. Check actions, filters, ranking and chart bindings.
    board = xml.find('dashboards/dashboard'); assert set(z.get('name') for z in board.findall('.//zone') if z.get('name'))==set(METRICS)
    p = xml.find('./datasources/datasource[@name="Parameters"]/column'); assert p.get('value')=='"Ken Griffey Jr."' and len(p.findall('.//member'))==184
    target = '[Parameters].'+p.get('name'); assert board.find('.//zone[@type-v2="paramctrl"]').get('param')==target
    action = xml.find('.//actions/edit-parameter-action'); assert action.find('source').get('worksheet')=='WAR' and action.find('activation').get('type')=='on-select'
    assert action.find('.//param[@name="target-parameter"]').get('value')==target and ':Name:' in action.find('.//param[@name="source-field"]').get('value')
    clear = xml.find('.//actions/action'); assert clear.find('source').get('worksheet')=='WAR' and clear.find('.//param[@name="target"]').get('value')=='WAR'
    assert all(s in clear.find('link').get('expression') for s in ['Never','Always'])
    calc = {c.get('caption'):c.find('calculation').get('formula') for c in xml.findall('./datasources/datasource/column') if c.find('calculation') is not None}
    assert target in calc['Selection'] and '1000' in calc['WAR sort']
    for m in METRICS:
        w=xml.find(f'./worksheets/worksheet[@name="{m}"]'); assert w.find('.//mark').get('class')=='Bar' and f':{m}:' in w.findtext('.//cols')
        assert f':{m} row:' in w.findtext('.//rows') and f':{m} sort:' in w.find('.//shelf-sort-v2').get('measure-to-sort-by')
        if m!='WAR':
            assert w.find('.//filter/groupfilter').get('member')=='true' and m+' window' in w.find('.//filter').get('column')
            assert calc[m+' window']==f'ABS([{m}Rank] - {{ FIXED : MAX(IF [Name] = {target} THEN [{m}Rank] END) }}) <= 5'
    return {'sha256':hashlib.sha256(BOOK.read_bytes()).hexdigest(),'player_count':len(data),'verified_ranks':len(data)*4,'samples':samples}

if __name__=='__main__': print(json.dumps(verify(),indent=2))
