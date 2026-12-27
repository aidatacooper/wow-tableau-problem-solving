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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def select(e, name, options, default):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=options)


def gate(e, name, condition):
    e.add_calculated_field(name, f'IF {condition} THEN "Keep" ELSE "Skip" END',
                           datatype='string', role='dimension')
    return [dict(column=name, values=['Keep'])]


def control(name, x, y, width):
    return zone('paramctrl', x, y, width, 62, parameter=name, mode='compact')


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


def heading(e, expr):
    e.add_calculated_field('Heading', expr, datatype='string', role='dimension')
    e.add_worksheet('Heading')

    e.add_calculated_field('Chosen metric','[Parameters].[Select]',datatype='string',role='dimension')
    e.configure_chart('Heading',mark_type='Text',label='Heading',label_extra=['Chosen metric'],label_runs=[dict(text='The UK exports most of its ',fontsize=12),dict(field='Chosen metric',fontsize=12,fontcolor='#58B2AD'),dict(text=' to the US',fontsize=12,fontcolor='#58B2AD')])
    e.configure_worksheet_style('Heading', disable_tooltip=True,
                                pane_cell_style={'font-size':'15','text-align':'left'})


W, H, DASH = 650, 650, 'UK exports'
METRICS = ['Goods', 'Services', 'Goods & Services']


def model(hp, db, target):
    rows = []
    for metric in METRICS:
        pairs = db.execute_list_query(f'''SELECT "Destination Country", "{metric}" FROM {TABLE}
            WHERE "Destination Country" <> 'Other' ORDER BY 2 DESC, 1''')
        total = sum(value for _, value in pairs)
        cumulative = 0
        for pos, (country, value) in enumerate(pairs, 1):
            cumulative += value
            rows.append((metric, country, value, pos/len(pairs), cumulative/total, 0.2, 0.8))
    extract(hp, target, [('Series','s'), ('Country','s'), ('Billions','n'), ('Countries','n'),
                         ('Cumulative','n'), ('Fifth','n'), ('Threshold','n')], rows)


def render(e, _):
    select(e, 'Select', METRICS, 'Services')
    filters = gate(e, 'Selected', '[Series] = [Parameters].[Select]')
    heading(e, '"The UK exports most of its " + [Parameters].[Select] + " to the US"')
    for field in ('Countries','Cumulative','Fifth','Threshold'):
        e.set_field_format(field, 'p0%')
    e.set_field_format('Billions','n0.0')
    plots=[]
    for which in METRICS:
        flag='Show '+which
        e.add_calculated_field(flag,"[Parameters].[Select]='"+which+"'",datatype='boolean',role='dimension')
        name='Exports '+which
        e.add_worksheet(name)
        e.configure_chart(name, mark_type='Bar', rows=['SUM(Cumulative)'], columns=['SUM(Countries)'],
                          detail='Country', filters=filters,
                          tooltip=['ATTR(Series)','AVG(Billions)','AVG(Fifth)','AVG(Threshold)'])
        for metric, value in [('Countries','Fifth'),('Cumulative','Threshold')]:
            ref = e.add_reference_line(name, axis_field=f'SUM({metric})', value_field=f'AVG({value})',
                                       formula='average', label_type='value', tooltip='<Value>')
            e.configure_reference_line_style(name, ref.split("'")[1], {'stroke-color':'#444444','stroke-size':'1'})
        e.configure_custom_tooltip(name,[dict(text='The UK exports £'),dict(field='AVG(Billions)',bold=True),dict(text='bn of '),dict(field='ATTR(Series)'),dict(text=' to '),dict(field='Country',bold=True,fontcolor='#249793'),dict(text=' ('),dict(field='SUM(Cumulative)'),dict(text=')')])
        unclutter(e, name, hide_gridlines=True, axis_style={'encodings':[dict(field='SUM('+f+')',scope=sc,range_type='fixed',min=-0.02,max=mx,**{'class':'0'}) for f,sc,mx in [('Countries','cols',1.065),('Cumulative','rows',1.05)]],'per_field':[dict(field='SUM(Countries)',scope='cols',attr='title',value='% of Countries'),dict(field='SUM(Cumulative)',scope='rows',attr='title',value=which)]},pane_mark_style={'mark-color':'#74b8b3','size':'4.15'})
        panel=sheet(name,3,181,640,464)
        panel['visibility']=dict(field=flag,initially_visible=which=='Services')
        plots.append(panel)
    dashboard(e, [text('UK goods and services exports by destination, 2013\n(£bn)',6,2,640,81,18),
                  control('Select',6,85,165), sheet('Heading',9,142,633,36), *plots])


if __name__ == "__main__":
    build()
