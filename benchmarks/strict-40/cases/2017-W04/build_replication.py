"""Recover eleven original season sheets and build a native Tableau union."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from cwtwb import TWBEditor
from cwtwb.physical_union import set_excel_union_connection
from openpyxl import Workbook
from tableauhyperapi import Connection, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'
W, H, DASH = 1078, 914, 'Common baseline chart'
COLUMNS = 'Rk Player Team Pos Comp Att Pct Att/G Yds Avg Yds/G TD Int 1st 1st% Lng 20+ 40+ Sck Rate'.split()
YEARS = [str(i) for i in range(2006,2017)]


def restore(hp, file):
    a,b = json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data']
    for lock in (a,b):
        if sha256((ROOT / lock['file']).read_bytes()).hexdigest()!=lock['sha256']:
            raise ValueError('Input checksum changed')
    # The pivoted export retains the actual source sheet and fifteen metrics.
    # Recover the other two fields from the matching unpivoted export only
    # after comparing all 8,880 values and all four key columns.
    records = defaultdict(dict)
    with Connection(hp.endpoint,str(ROOT/a['file'])) as db:
        for metric,value,player,pos,year,team in db.execute_list_query(
                'SELECT "Pivot Field Names","Pivot Field Values","Player","Pos","Sheet","Team" FROM "Extract"."Extract"'):
            row = records[year,player,pos,team]
            if metric in row:
                raise ValueError('Duplicate pivot key')
            row[metric]=value
    expected = set(COLUMNS)-{'Player','Pos','Team','Lng','1st%'}
    assert len(records)==592 and all(row.keys()==expected for row in records.values())
    seasons=defaultdict(list)
    with Connection(hp.endpoint,str(ROOT/b['file'])) as db:
        cols=','.join('"'+c+'"' for c in COLUMNS)
        for year,*values in db.execute_list_query(f'SELECT "Sheet",{cols} FROM "Extract"."Extract" ORDER BY "Sheet","Rk","Player"'):
            full=dict(zip(COLUMNS,values))
            pivot=records.pop((str(year),full['Player'],full['Pos'],full['Team']))
            if not all(full[c]==v for c,v in pivot.items()):
                raise ValueError('Exports disagree')
            seasons[str(year)].append(full)
    assert not records and sorted(seasons)==YEARS
    book=Workbook(write_only=True)
    players=defaultdict(list)
    for year in YEARS:
        sheet=book.create_sheet(year)
        sheet.append(COLUMNS)
        for row in seasons[year]:
            sheet.append([row[c] for c in COLUMNS])
            players[row['Player']].append(row['Yds'])
    book.save(file)
    return sorted(p for p,yds in players.items() if len(yds)>=3 and sum(yds)>=2000)


def build():
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        file=Path(tmp)/'seasons.xlsx'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={'log_config':''}) as hp:
            players=restore(hp,file)
        e=TWBEditor('')
        field_types={c:'integer' for c in COLUMNS}
        field_types.update({c:'string' for c in ('Player','Team','Pos','Lng')})
        field_types.update({c:'real' for c in ('Pct','Att/G','Avg','Yds/G','1st%','Rate')})
        set_excel_union_connection(e,file,YEARS,name='Seasons',datatypes=field_types)
        render(e,players)
        candidate=Path(tmp)/OUT.name
        e.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def render(e, choices):
    # Evaluate eligibility and yardage on Tableau's physical UNION ALL.
    e.add_calculated_field('Eligible','IF {FIXED [Player]: COUNTD([Sheet])} >= 3 AND {FIXED [Player]: SUM([Yds])} >= 2000 THEN "Yes" ELSE "No" END',datatype='string',role='dimension')
    e.add_calculated_field('Season','[Sheet]',datatype='string',role='dimension')
    e.add_calculated_field('Yards','[Yds]',datatype='integer')
    for field, expr in [('Seasons Played','1'), ('Cumulative Passing Yards','[Yds]')]:
        terms = [
            f'IF [Sheet] >= "{y}" THEN {{FIXED [Player]: SUM(IF [Sheet] = "{y}" THEN {expr} ELSE 0 END)}} ELSE 0 END'
            for y in YEARS
        ]
        e.add_calculated_field(field,' + '.join('('+term+')' for term in terms), datatype='integer')
    e.add_calculated_field('Final','IF [Sheet]={FIXED [Player]: MAX([Sheet])} THEN {FIXED [Player]: SUM([Yds])} END', datatype='integer')
    e.add_parameter('Pick a QB', datatype='string', default_value='Kirk Cousins', domain_type='list', allowed_values=choices)
    e.add_calculated_field('Highlight', 'IF [Player]=[Parameters].[Pick a QB] THEN "Selected" ELSE "Others" END', datatype='string', role='dimension')
    e.add_calculated_field('Player season', '[Player]+[Season]', datatype='string', role='dimension')
    e.add_calculated_field('Endpoint', 'IF [Player]=[Parameters].[Pick a QB] THEN [Final] END', default_format='n#,##0')
    e.add_calculated_field('Question', '"How does " + [Parameters].[Pick a QB] + " compare to the best passing yard QBs?"', datatype='string', role='dimension')
    e.add_worksheet('Question')
    e.configure_chart('Question', mark_type='Text', label='Question')
    e.configure_worksheet_style('Question', disable_tooltip=True, pane_cell_style={'font-size':'15','text-align':'center'})
    name = 'Career paths'
    e.add_worksheet(name)
    x, y, end = 'MIN(Seasons Played)', 'SUM(Cumulative Passing Yards)', 'SUM(Endpoint)'
    e.configure_layered_chart(name, columns=[x], rows=[y, end], filters=[dict(column='Eligible',values=['Yes'])], panes=[
        dict(axis=y, mark_type='Line', path='Season', detail='Player', color='Highlight', tooltip=['SUM(Yards)'],
             color_map={'Selected':'#56cece','Others':'#b3b8b8'}, mark_style={'size':'0.82'}),
        dict(axis=end, mark_type='Circle', label=end, detail='Player season', tooltip=['Player','Season','SUM(Yards)',y],
             mark_style={'mark-color':'#56cece','size':'2.7'})])
    e.configure_worksheet_style(name, hide_table_dividers=True, hide_zeroline=True,
        axis_style={'per_field':[dict(field=end,scope='rows',attr='display',value='false'),
                                dict(field=x,scope='cols',attr='title',value='Seasons Played')]})
    for i in range(2):
        e.configure_custom_tooltip(name, [dict(text='In '),dict(field='Season'),dict(text=', '),dict(field='Player',bold=True),
            dict(text=' threw '),dict(field='SUM(Yards)'),dict(text=' yards.\nCareer total   '),dict(field=y)], pane_index=i)
    dashboard(e, [sheet('Question',15,4,878,64), sheet(name,5,74,921,834),
        zone('paramctrl',930,70,145,66,parameter='Pick a QB',mode='compact'),
        text('■  Selected',937,147,136,30,11,'#56cece'), text('■  Others',937,178,136,30,11,'#a3aaaa')])


if __name__ == "__main__":
    build()
