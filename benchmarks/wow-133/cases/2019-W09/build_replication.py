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

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 3, width or W-28, 42, size, TEAL)



W, H, DASH = 1000, 600, 'City rankings'
STATES = dict(zip('Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming'.split('|'),
                  'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()))


def model(hp, db, target):
    data = query(db, '"City", "State", SUM("Sales"), SUM("Profit"), SUM("Quantity")',
                 'GROUP BY 1,2 ORDER BY 3 DESC, 1,2')
    records = []
    for j,(city,state,s,p,q) in enumerate(data):
        page = f'{j//10*10+1:03d} – {min(j//10*10+10,len(data)):03d}'
        bounds = [max(0,max(row[m] for row in data)) if j%2==0 else
                  min(0,min(row[m] for row in data)) for m in (2,3,4)]
        records.append((city+', '+STATES[state],state,page,j+1,-j,s,p,q,*bounds))
    packed(hp,target,'Location|State|Ranks|Position:i|Order:i|Sales:n|Profit:n|Quantity:n|Sales span:n|Profit span:n|Quantity span:n',records)


def render(e):
    pages = [f'{j+1:03d} – {min(j+10,604):03d}' for j in range(0,604,10)]
    param(e,'Page',pages[0],pages)
    filters = kept(e,'[Ranks]=[Parameters].[Page]')
    zones = [heading('WEEK 9: CAN YOU REMOVE THE SCROLL BAR?',928,15),
             text('#WORKOUTWEDNESDAY2019     /     WEEK 09     /     CHALLENGE BY: LUKE STANKE',10,559,980,36,11)]
    for i,(name,x,w) in enumerate([('Sales',7,427),('Profit',436,278),('Quantity',716,276)]):
        e.set_field_format(name,'c$#,##0' if i<2 else 'n#,##0')
        value,span = f'SUM({name})',f'SUM({name} span)'
        e.add_worksheet(name)
        e.configure_layered_chart(name, rows=['Location'], columns=[value,span], axis_shelf='cols',
            sort_field='Location',sort_descending='SUM(Order)',
            filters=filters,
            panes=[dict(axis=value,mark_type='Bar',label=value,tooltip=['SUM(Position)'],
                        mark_style={'mark-labels-show':'true','size':'0.52','mark-color':'#ed7470'}),
                   dict(axis=span,mark_type='Circle',mark_style={'mark-transparency':'0','size':'0.01'})])
        fields = [('cols',value),('cols',span)] + ([('rows','Location')] if i else [])
        axes=hide(*fields)
        axes['encodings']=[dict(field=span,scope='cols',synchronized='true',fold='true',**{'class':'0'})]
        e.configure_custom_label(name,[dict(field=value,fontsize=11)],pane_index=0)
        style(e,name,axis_style=axes,hide_zeroline=i!=1,pane_cell_style={'font-size':'11'},
              header_formats=[dict(field='Location',attr='width',value='152' if i==0 else '2'),dict(field='Location',attr='font-size',value='11' if i==0 else '1'),dict(field='Location',attr='color',value='#555555' if i==0 else '#FFFFFF')])
        zones.extend([text(name+'  ▼',x+(176 if i==0 else 34),72,189,35,11),sheet(name,x,115,w,437)])
    zones.append(control('Page',10,49,157))
    dashboard(e,zones)

if __name__ == "__main__":
    build()
