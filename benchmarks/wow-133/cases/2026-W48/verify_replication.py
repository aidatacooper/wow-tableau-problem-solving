"""Recalculate the business results independently of the workbook builder."""
from collections import defaultdict
from hashlib import sha256
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import zipfile
from tableauhyperapi import HyperProcess, Connection, Telemetry
from cwtwb.validator import load_workbook_root, validate_against_schema

ROOT = Path(__file__).resolve().parent
BOOK = ROOT / 'outputs/replicated-workbook.twbx'


def read(db, q):
    t = next(t for t in db.catalog.get_table_names('Extract')
             if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(q.replace('@', str(t)))


W,H,DASH=1400,800,'density'
INPUT=0
REQUIRED_PARAMS=["Batter","Batting side"]
ACTION_ONLY=["Batter"]

def audit(src,dst,xml,params,hp,paths):
    import base64,csv
    rows=src('select player_name,stand,pitch_x,pitch_y,hit_y,hr_y,is_hit,is_ab,is_hr,zone,zone_label_x,zone_label_y from @')
    names=defaultdict(lambda:[0,0,0,0])
    grouped=defaultdict(lambda:[0,0,0,0])
    for name,side,x,y,hit,hr,h,ab,r,z,lx,ly in rows:
        player=' '.join(reversed(name.split(', ')))
        for record in [names[player],grouped[player,side],grouped[player,side,z]]:
            for i,v in enumerate([1,h,ab,r]):record[i]+=v
    ranking=sorted(names,key=lambda x:(-names[x][3],-names[x][1]/names[x][2],x))
    assert len(ranking)==20 and len(rows)==52360
    assert names['Shohei Ohtani']==[2940,172,611,55]
    assert names['Aaron Judge']==[2762,179,541,53]
    b=dst('select "Hitter",min("Position"),COUNT(*),sum("Hits"),sum("AB"),sum("HR") from @ group by 1 order by 2')
    assert [r[0] for r in b]==ranking
    for name,pos,*totals in b:assert totals==names[name] and int(pos[:2])==ranking.index(name)+1
    for player,side,z,*v in dst('select "Hitter","Stand","Zone",count(*),sum("Hits"),sum("AB"),sum("HR") from @ group by 1,2,3'):
        assert v==grouped[player,side,z],(player,side,z,v)
    assert dst('select count(*),count("pitch_y"),count("hit_y"),count("hr_y"),count("zone_label_x") from @')[0]==[52360,51837,2958,810,51837]
    original=sorted((str((x,y,u,v,p,q)),name,side) for name,side,x,y,u,v,h,a,r,z,p,q in rows)
    current=sorted((str(tuple(z)),name,side)for name,side,*z in dst('select "Original","Stand","pitch_x","pitch_y","hit_y","hr_y","zone_label_x","zone_label_y" from @'))
    assert original==current
    assert len(xml.findall('.//worksheet[@name="Densities"]//mark[@class="Heatmap"]'))==2
    palettes=[a.get('palette') for a in xml.findall('.//encoding[@attr="density-color"]')]
    assert palettes==['gray_10_0','red_gold_10_0']
    bg=xml.find('./datasources/datasource/mapped-images/mapped-image')
    assert bg.find('image-options').get('show-entire-image')=='true' and bg.find('image-options').get('lock-aspect-ratio','false')=='false'
    assert bg.find('mapping').attrib==dict(left='-2.0',right='2.0',bottom='-1.0',top='2.0',x='[pitch_x]',y='[pitch_y]')
    zones=[e for e in xml.findall('.//dashboard//zone') if e.get('name') in ('Densities','Homers','Averages')]
    assert len(zones)==3 and len({tuple(e.get(k) for k in 'xywh') for e in zones})==1
    assert abs(int(zones[0].get('w'))*W/int(zones[0].get('h'))/H-.7)<.01
    return dict(top3={k:names[k] for k in ranking[:3]},pitches=len(rows),locations=51837,sideTotals={s:grouped['Cal Raleigh',s] for s in 'LR'})


def verify():
    if not __debug__:
        raise RuntimeError('Assertions are required')
    meta = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())
    paths = []
    for row in meta['extracted_data']:
        f = ROOT / row['file']
        assert sha256(f.read_bytes()).hexdigest() == row['sha256']
        paths.append(f)
    assert sha256(BOOK.read_bytes()).hexdigest() != meta['source_workbook']['sha256']
    xml = load_workbook_root(BOOK)
    result = validate_against_schema(xml)
    assert result.schema_available and not result.errors, result.errors
    dash,*others = xml.findall('./dashboards/dashboard')
    assert [x.get('name') for x in others]==globals().get('MORE',[])
    assert dash.get('name') == DASH
    sz = dash.find('size')
    if globals().get("AUTO",False):assert sz.get("sizing-mode")=="automatic"
    else:assert int(sz.get('maxwidth')) == W and int(sz.get('maxheight')) == H, sz.attrib
    sheets = {node.get('name') for node in xml.findall('./worksheets/worksheet')}
    assert sheets and all(dash.find(f".//zone[@name='{s}']") is not None or any(s in (r.text or '') for r in xml.iter('run')) for s in sheets)
    params = {c.get('caption') or c.get('name'):c for c in xml.findall("./datasources/datasource[@name='Parameters']/column")}
    assert set(params) == set(REQUIRED_PARAMS), (set(params), REQUIRED_PARAMS)
    assert len(xml.findall("./dashboards/dashboard//zone[@type-v2='paramctrl']")) == len([k for k in params if k not in globals().get('ACTION_ONLY',[]) and not k.startswith('Hover ')])
    with TemporaryDirectory() as temp, zipfile.ZipFile(BOOK) as z, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp:
        assert z.testzip() is None
        assert len([m for m in z.namelist() if m.endswith('.twb')]) == 1
        import csv
        with paths[1].open(encoding='utf-8') as stream:
            asset,=csv.DictReader(stream)
        images=[m for m in z.namelist() if m.lower().endswith(('.png','.jpg','.jpeg','.svg','.twbx','.gif','.bmp'))]
        assert len(images)==1 and images[0].lower().endswith('.png') and sha256(z.read(images[0])).hexdigest()==asset['sha256']
        model, = [m for m in z.namelist() if m.endswith('.hyper')]
        target = Path(temp) / 'result.hyper'
        target.write_bytes(z.read(model))
        with Connection(hp.endpoint,str(paths[INPUT])) as origin, Connection(hp.endpoint,str(target)) as result_db:
            def src(q): return read(origin,q)
            def dst(q): return read(result_db,q)
            numbers = audit(src,dst,xml,params,hp,paths)
    summary = dict(acceptance=["native-model","package"],dashboard=DASH, sheets=sorted(sheets), controls=sorted(params), xsd_hard_errors=0,
                   sha256=sha256(BOOK.read_bytes()).hexdigest(), business=numbers)
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True))


if __name__ == '__main__':
    verify()
