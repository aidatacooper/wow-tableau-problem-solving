"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
from datetime import date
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


def box(kind, x, y, width, height, **fields):
    p = dict(x=round(x/W*100000), y=round(y/H*100000),
             w=round(width/W*100000), h=round(height/H*100000))
    return dict(type=kind, absolute=p, **fields)


def text(value, x, y, w, h, size=11, color='#333333', **kw):
    return box('text', x, y, w, h, text=value, font_size=size, font_color=color, **kw)


def view(name, x, y, w, h, fit='entire', **kw):
    return box('worksheet', x, y, w, h, name=name, show_title=False, fit=fit, **kw)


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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())
W,H,DASH=900,700,'volume'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    a=sql(db,'select "Order Date","Region","Quantity" from @')
    b=Counter()
    for d,k,v in a:b[date(d.year,d.month,1),k]+=v
    info=round(max(sum(v for (mo,k),v in b.items() if mo==d) for d,k in b)/500)*500
    write_model(hp,target,'Month:d|Region:t|Units:i|Season:t',[(d,k,v,d.strftime('%b')) for (d,k),v in b.items()])
    return info

def render(e,info):
    active='Chosen regions';month='Selected months'
    e.add_set(active,'Region',members=[])
    e.add_set(month,'Month',members=[])
    dimension(e,'Status',"IF [Chosen regions] THEN 'Active' ELSE 'Rest' END")
    dimension(e,'Caption',"IF [Region]='Central' THEN 'CENTRAL REGION' ELSE '' END")
    dimension(e,'Other title',"IF [Region]='Central' THEN '' ELSE UPPER([Region]) END")
    dimension(e,'Lead',"IF [Region]='Central' THEN 'UNITS SOLD | ' ELSE '' END")
    dimension(e,'Pre',"IF [Region]='Central' THEN 'IN THE | ' ELSE '' END")
    e.add_calculated_field('Regional',"IF [Chosen regions] THEN [Units] END")
    e.add_calculated_field('Matching',"IF [Season]={FIXED : MAX(IF [Selected months] THEN [Season] END)} THEN [Units] END")
    e.add_calculated_field('Units level',"ROUND(SUM([Units])/500,0)*500")
    e.add_calculated_field('Strip','1.0')
    for k in ['Units','Regional','Matching','Units level']:e.set_field_format(k,'n#,##0')
    ink='#57606C';accent='#1170AA'
    colors={'Active':accent,'Rest':ink}
    e.set_datasource_color_palette('Status',colors)
    t='Totals'
    e.add_worksheet(t)
    e.configure_chart(t,mark_type='Text',columns=['Region'],label='SUM(Units)',label_extra=['Lead','Caption','Pre','Other title'],color='Status',color_map=colors)
    e.configure_custom_label(t,[dict(field='Lead',fontsize=12,fontname='Tableau Light',fontcolor=ink),dict(field='SUM(Units)',fontsize=12,bold=True,fontname='Tableau Bold',fontcolor=ink),dict(text='\n',fontsize=8),dict(field='Pre',fontsize=8,fontcolor=ink),dict(field='Other title',fontsize=8,fontname='Tableau Light',fontcolor=ink),dict(field='Caption',fontsize=8,fontname='Tableau Bold',fontcolor=ink)])
    def mask(name):
        clean(e,name,hide_axes=True,hide_gridlines=True,hide_zeroline=True,disable_tooltip=True,hide_band_color=True,
              header_formats=[dict(field='Region',attr='display',value='false')],
              label_formats=[dict(field='Region',attr='display',value='false')],
              axis_style={} if name==t else dict(encodings=[{'field':'MIN(Strip)','scope':'rows','class':'0','type':'space','attr':'space','field-type':'quantitative','range-type':'fixed','min':-0.24,'max':1.24}]),
              pane_cell_style={'text-align':'center','vertical-align':'center'},
              pane_mark_style={'size':'2.2','has-stroke':'true','stroke-color':'#ffffff'} if name!='Totals' else {})
    mask(t)
    e.add_worksheet('Selection')
    e.configure_chart('Selection',mark_type='Bar',columns=['Region'],rows=['MIN(Strip)'],color='Status',color_map=colors)
    mask('Selection')
    n='Monthly volume';e.add_worksheet(n)
    # The line is split by set membership. The area duplicates only the selected line.
    e.configure_layered_chart(n,columns=['EXACTDATE(Month)'],rows=['SUM(Regional)','SUM(Units)'],
        panes=[dict(axis='SUM(Regional)',mark_type='Area',mark_style={'mark-color':'#99C3DB'}),
               dict(axis='SUM(Units)',mark_type='Line',label='SUM(Matching)',color='Status',color_map=colors,tooltip=['Units level'],mark_style={'mark-color':ink,'size':'0.45','mark-labels-show':'true','mark-labels-cull':'true'})])
    x='EXACTDATE(Month)';y='SUM(Regional)'
    e.set_field_format('Month','*mm-yy')
    axes=dict(per_field=[dict(field=k,scope=axis,attr='title',value='',**{'class':'0'}) for k,axis in [(x,'cols'),(y,'rows'),('SUM(Units)','rows')]]+[dict(field=y,attr='width',value='72'),dict(attr='font-size',value='7'),dict(attr='color',value='#777D85')],
      encodings=[{'field':y,'scope':'rows','attr':'space','class':'0','type':'space','field-type':'quantitative','major-origin':'0','major-spacing':'500'},
                 {'field':x,'scope':'cols','attr':'space','class':'0','type':'space','field-type':'quantitative','major-origin':'#2015-01-01#','major-spacing':'1','major-units':'quarters'}])
    clean(e,n,axis_style=axes,disable_tooltip=True,hide_zeroline=True,hide_gridlines=False,header_formats=[dict(field='SUM(Units)',attr='display',value='false')],
        panes_style={'2':dict(datalabel_style={'font-size':'8','color-mode':'match','font-family':'Tableau Medium'})})
    ref=e.add_reference_line(n,axis_field='SUM(Units)',value_field='Units level',scope='per-table',formula='max',label_type='custom',label='UNITS SOLD',tooltip='',pane_index=1)
    e.configure_reference_line_style(n,ref.split("'")[1],{'line-pattern-only':'solid','stroke-color':'#F4F4F5','line-visibility':'on','stroke-size':'1','text-align':'left','vertical-align':'center','color':'#81848A','font-size':'7','fill-above':'#00000000','fill-below':'#00000000'})
    def caption(value,h,size,strong=False,alignment=0):
        return dict(type='text',fixed_size=h,runs=[dict(text=value,font_size=size,font_color=ink if size>8 else '#858585',
               font_name='Tableau Bold' if strong else 'Tableau Light',bold=strong,font_alignment=alignment)])
    def chart(name,h):
        return dict(type='worksheet',name=name,fixed_size=h,show_title=False,fit='entire')
    credits=dict(type='container',direction='horizontal',fixed_size=25,children=[
            dict(caption('DESIGNED BY @CURTISHARRIS_',25,7),fixed_size=385),
            dict(caption('#WORKOUTWEDNESDAY2018 | WEEK 47',25,7,alignment=2),fixed_size=465)])
    assemble(e,[box('container',25,25,850,650,direction='vertical',children=[
                caption('HOW DOES UNIT VOLUME COMPARE ACROSS REGIONS?',32,14,True),
                caption('CLICK A REGION TO GET STARTED',28,11),
                chart('Totals',100),chart('Selection',8),chart(n,457),credits])])
    e.add_dashboard_set_action(DASH,'Totals',active,event_type='on-select',caption='Show region',
        single_select=False,selection_mode='assign',clear_option='exclude-all')
    for event in ['on-select','on-hover']:
        e.add_dashboard_set_action(DASH,n,month,event_type=event,caption='Compare months '+event,
            single_select=True,selection_mode='assign',clear_option='exclude-all')


if __name__=='__main__':build()
