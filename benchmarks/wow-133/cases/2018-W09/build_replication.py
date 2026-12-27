"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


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


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


def query(db, expression):
    return db.execute_list_query(expression.replace('@table', '"Extract"."Extract"'))


def parameter(e, name, values, default, kind='string'):
    e.add_parameter(name, datatype=kind, default_value=str(default), domain_type='list',
                    allowed_values=[str(v) for v in values])


def select(e, formula):
    e.add_calculated_field('Selection', 'IF ' + formula + ' THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column='Selection', values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 63, parameter=name, mode='compact')


def clean(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
        hide_gridlines=True, hide_zeroline=True, hide_table_dividers=True, **style)


def fix(x, y):
    return {'x': {'min': str(x[0]), 'max': str(x[1])}, 'y': {'min': str(y[0]), 'max': str(y[1])}}


def string(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


W,H,DASH=1000,600,'The MLB diversity gap'
COLORS={'White':'#ffffff','Minority':'#55a83d','Above':'#070707','Below':'#070707','Gap':'#242424'}


def model(hp,db,target):
    years=defaultdict(lambda:[0.,0.])
    for y,r,pct in query(db,'SELECT "Year","Ethnicity","% of Players" FROM @table'):
        years[y][int(r!='White')]+=pct
    rows=[]
    for year,(white,minority) in sorted(years.items()):
        for side,neighbor in [('L',year-1),('R',year+1)]:
            w,m=years.get(neighbor,years[year])
            w,m=(w+white)/2,(m+minority)/2
            x=year+(.5 if side=='R' else -.5)
            boundaries=[0,m-.003,m+.003,w-.003,w+.003,1.]
            for j,strip in enumerate(['Below','Minority','Gap','White','Above']):
                for k in (0,1):
                    v=(0 if side=='L' else 3) + (1 if side=='L' else -1)*k
                    rows.append((str(year),strip,str(v),x,boundaries[j+k],white,minority,
                            (white+.034 if strip=='White' else minority-.032) if strip in ('White','Minority') else None))
    extract(hp,target,[('Season','s'),('Band','s'),('Corner','s'),('Year','n'),('Position','n'),('White','n'),
        ('Minority','n'),('Caption position','n')],rows)


def render(e):
    e.add_set('Focus','Season',members=[])
    string(e,'Caption','IF [Focus] AND [Band]="White" THEN STR(ROUND([White]*100,1))+"%" ELSEIF [Focus] AND [Band]="Minority" THEN STR(ROUND([Minority]*100,1))+"%" ELSE "" END')
    for f in ('White','Minority','Position'):
        e.set_field_format(f,'p0.0%')
    e.set_field_format('Year','n0')
    e.add_worksheet('MLB')
    e.configure_layered_chart('MLB',columns=['AVG(Year)'],rows=['MIN(Position)','MIN(Caption position)'],
        panes=[dict(axis='MIN(Position)',mark_type='Polygon',detail='Season',path='Corner',color='Band',color_map=COLORS,
                    tooltip=['MIN(White)','MIN(Minority)'],mark_style={'has-stroke':'false'}),
               dict(axis='MIN(Caption position)',mark_type='Text',label='Caption',detail='Season',color='Band',color_map=COLORS,
                    tooltip=['MIN(White)','MIN(Minority)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
    for i in range(2):
        e.configure_custom_tooltip('MLB',[dict(text='Season    '),dict(field='Season',bold=True),
            dict(text='\nWhite players    '),dict(field='MIN(White)'),dict(text='\nMinority players    '),dict(field='MIN(Minority)')],pane_index=i)
    clean(e,'MLB',background_color='#070707',hide_axes=True,axis_style={'encodings':[
        dict(field='AVG(Year)',scope='cols',range_type='fixed',min=1946.5,max=2016.5),
        dict(field='MIN(Position)',scope='rows',range_type='fixed',min=0,max=1),
        dict(field='MIN(Caption position)',scope='rows',range_type='fixed',min=0,max=1,synchronized='true',fold='true')]})
    dashboard(e,[text('THE MLB DIVERSITY GAP',25,8,700,59,25),
        text('Hover anywhere in a season to compare the shares of white players and players of color.',25,67,940,41,13,'#555555'),
        sheet('MLB',31,119,938,393),*[text(str(y),18+round((y-1947)*13.4),518,55,30,9,'#666666') for y in (1947,1955,1965,1975,1985,1995,2005,2016)],
        text('Source    Society for American Baseball Research     /     Design    Rody Zakovich',25,555,886,38,11,'#555555')])
    e.add_dashboard_set_action(DASH,'MLB','Focus',event_type='on-hover',caption='Reveal season labels',
        clear_option='exclude-all',single_select=True,selection_mode='assign')


if __name__ == '__main__':
    build()
