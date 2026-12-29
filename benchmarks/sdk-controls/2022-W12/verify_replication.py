"""player-grain, team-statistics, chart-contract: verify the actual package."""
import csv, hashlib, io, json, statistics, zipfile
from collections import Counter, defaultdict
from pathlib import Path
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry
from cwtwb.validator import validate_against_schema

HERE = Path(__file__).resolve().parent

def verify():
    lock=json.loads((HERE/'inputs/source-lock.json').read_text())['extracted_data'][0]
    source=next((HERE/'inputs').glob('*.hyper'))
    assert hashlib.sha256(source.read_bytes()).hexdigest()==lock['sha256']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={'log_config':''}) as h, Connection(h.endpoint,source) as c:
        players,teams=sorted(map(str,c.catalog.get_table_names('Extract')))
        flags=dict(c.execute_list_query(f'SELECT "Team","Playoffs" FROM {teams}'))
        roster=c.execute_list_query(f'SELECT "Player Code","Name","Age","Team","League" FROM {players}')
    by_code={code:(name,age,team,league) for code,name,age,team,league in roster}
    ages=defaultdict(list)
    for _,_,age,team,_ in roster: ages[team].append(age)
    summary={}
    for team,values in sorted(ages.items()):
        q1,med,q3=statistics.quantiles(values,n=4,method='inclusive')
        inner=[v for v in values if q1-1.5*(q3-q1)<=v<=q3+1.5*(q3-q1)]
        summary[team]=[len(values),q1,med,q3,min(inner),max(inner)]
    order={team:f'{i:02} {team}' for flag in (0,1) for i,team in enumerate(sorted((t for t in ages if flags[t]==flag),key=lambda t:(-summary[t][2],t)),1)}
    artifact=HERE/'outputs/replicated-workbook.twbx'
    with zipfile.ZipFile(artifact) as z:
        assert z.testzip() is None
        root=etree.fromstring(z.read('replicated-workbook.twb'))
        rows=list(csv.DictReader(io.StringIO(z.read('players.csv').decode('utf-8-sig'))))
    assert len(rows)==len(by_code)==len(roster)==1243 and len(flags)==len(ages)==30
    assert {r['Player Code'] for r in rows}==set(by_code)
    assert Counter(r['League'] for r in rows)=={'AL':615,'NL':628}
    assert len(set(r['Jitter'] for r in rows))==1243
    for r in rows:
        team=r['Team']; code=r['Player Code']
        assert by_code[code]==(r['Name'],int(r['Age']),team,r['League'])
        assert r['Postseason']==('1. Playoff Teams' if flags[team] else '2. No Playoffs')
        assert r['Team Order']==order[team] and 0<=float(r['Jitter'])<1
        assert [float(r[k]) for k in ('Q1','Median','Q3','Lower Whisker','Upper Whisker')]==summary[team][1:]
    xsd=validate_against_schema(root); assert xsd.schema_available and not xsd.errors,xsd.errors
    assert root.xpath('//worksheet/@name')==['Player ages by team']
    assert root.xpath('//connection[@class="textscan"]/@filename')==['players.csv']
    assert root.xpath('//worksheet//mark/@class')==['Circle'] and 'Player Code' in root.xpath('//encodings/lod/@column')[0]
    cols=root.xpath('string(//worksheet/table/cols)'); assert cols.index('Postseason')<cols.index('Team Order')<cols.index('Jitter')
    assert 'sum:Age:qk' in root.xpath('string(//worksheet/table/rows)')
    assert root.xpath('//worksheet//filter/groupfilter/@member')==['"AL"']
    assert 'League' in root.xpath('//zone[@type-v2="filter"]/@param')[0]
    assert root.xpath('//dashboard/size/@maxwidth')==['1200'] and root.xpath('//dashboard/size/@maxheight')==['800']
    refs=root.xpath('//worksheet//reference-line'); assert len(refs)==1
    box=refs[0]; assert box.get('scope')=='per-cell' and box.get('boxplot-whisker-type')=='standard'
    assert box.get('boxplot-mark-exclusion')=='false' and box.get('value-column')==box.get('axis-column')==root.xpath('string(//worksheet/table/rows)').strip()
    assert len(root.xpath('//worksheet//encodings/lod'))==1
    tip=root.xpath('string(//customized-tooltip)'); assert all(k in tip for k in ('attr:Name','attr:Team','sum:Age'))
    report={'sha256':hashlib.sha256(artifact.read_bytes()).hexdigest(),'player-grain':'pass: 1243/1243 identities and team memberships','team-statistics':'pass: all 30 teams, 5 statistics and sorted rank for every mark','chart-contract':'pass: package, XSD, shelves, league control, tooltip and references','teams_count_q1_median_q3_low_high':summary,'desktop':'pending','native_hinges_comparison':'pending'}
    return report

if __name__=='__main__': print(json.dumps(verify(),indent=2))
