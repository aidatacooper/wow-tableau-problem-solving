"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def inputs():
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    for row in rows:
        path = ROOT / row['file']
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Locked input differs: ' + path.name)
    return [ROOT / r['file'] for r in rows]


def sql(db, query):
    table = next(t for t in db.catalog.get_table_names('Extract')
                 if str(t) == '"Extract"."Extract"' or 'Orders_' in str(t))
    return db.execute_list_query(query.replace('@', str(table)))


def write_model(hp, dest, spec, rows):
    types = {'t': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    cols = [TableDefinition.Column(k, types[t]) for k, t in
            (c.rsplit(':', 1) for c in spec.split('|'))]
    table = TableDefinition(TableName('Extract', 'Extract'), cols)
    with Connection(hp.endpoint, str(dest), CreateMode.CREATE_AND_REPLACE) as output:
        output.catalog.create_schema('Extract')
        output.catalog.create_table(table)
        with Inserter(output, table) as data:
            data.add_rows(rows)
            data.execute()


def dimension(e, name, expression):
    e.add_calculated_field(name, expression, datatype='string', role='dimension')


def keep(e, name, expression):
    dimension(e, name, "IF " + expression + " THEN 'Keep' ELSE 'Skip' END")
    return [dict(column=name, values=['Keep'])]


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


def control(name, x, y, w, h=60, mode='compact'):
    return box('paramctrl', x, y, w, h, parameter=name, mode=mode)


def assemble(e, children):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=children))
    e.set_active_dashboard(DASH)


def clean(e, name, **kw):
    options = dict(hide_col_field_labels=True, hide_row_field_labels=True,
                   hide_table_dividers=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **dict(options, **kw))


def build():
    paths = inputs()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        model_path = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(paths[INPUT])) as db:
                info = prepare(hp, db, model_path)
        editor = TWBEditor('')
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W, H, DASH = 800, 600, 'Market basket'
INPUT = 1
REQUIRED_PARAMS = ['Top N']

def prepare(hp, db, target):
    # The join is executed by the Windows Excel driver before the build.
    # Keep one row per pair of lines, including repeated product groups in a basket.
    import csv
    path=ROOT/'inputs/pairs.csv'
    with path.open(encoding='utf-8-sig',newline='') as f:
        pairs=[(int(r['Row A']),int(r['Row B']),int(r['Order key']),
                r['First group'],r['Second group'],float(r['Sales A']),float(r['Sales B']))
               for r in csv.DictReader(f)]
    assert len(pairs)==len({r[:2] for r in pairs})==3514
    write_model(hp,target,'Row A:i|Row B:i|Order key:i|First group:t|Second group:t|Sales A:n|Sales B:n',pairs)
    return len(set(r[3:5] for r in pairs))


def render(e, n):
    e.add_parameter('Top N',datatype='integer',default_value='20',domain_type='range',
                    min_value='1',max_value=str(n),granularity='1')
    dimension(e,'Product Sub-Cats purchased together',"[First group] + ' & ' + [Second group]")
    e.add_calculated_field('Total Sales','[Sales A] + [Sales B]')
    e.set_field_format('Total Sales','n#,##0')
    s='Product Sub Categories Purchased Together';pair='Product Sub-Cats purchased together'
    e.add_worksheet(s)
    e.configure_chart(s,mark_type='Bar',rows=[pair],columns=['SUM(Total Sales)'],
        sort_descending='SUM(Total Sales)',label='SUM(Total Sales)',
        filters=[dict(column=pair, top='[Parameters].[Parameter 1]', by='SUM(Total Sales)')])
    clean(e,s,hide_zeroline=True,
        axis_style={'per_field':[dict(field='SUM(Total Sales)',scope='cols',attr='display',value='false')]},
        cell_formats=[dict(field=pair,attr='height',value='20')],
        header_formats=[dict(field=pair,attr='width',value='292'),dict(field=pair,attr='color',value='#476179')],
        pane_mark_style={'mark-color':'#4E79A7','mark-labels-show':'true'})
    e.configure_custom_tooltip(s,[dict(text=pair+':   '),dict(field=pair,bold=True),dict(text='\nTotal Sales:   '),dict(field='SUM(Total Sales)',bold=True)])
    def text(value,x,y,w,h,size,color,bold=False):
        return box('text',x,y,w,h,runs=[dict(text=value,font_color=color,font_alignment='0',font_size=size,
                 font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold)])
    assemble(e,[box('empty',0,0,800,600,style={'background-color':'#ffffff'}),
        text('What products do our customers buy in the same order?',10,8,784,39,18,'#4E79A7',bold=True),
        text('Or, what add-on products could we recommend to customers?',9,42,611,30,12,'#4E79A7'),
        text(s,13,77,594,35,12,'#4E79A7',bold=True),
        text('Filter to Top N Sub Cats',624,61,172,22,9,'#333333'),
        box('paramctrl',626,80,154,29,parameter='Top N',mode='typein',show_title=False),
        view(s,12,115,776,445,fit='width'),
        text('Original by @EmmaWhyte for #WorkoutWednesday',8,560,767,32,9,'#666666')])


if __name__ == '__main__':
    build()
