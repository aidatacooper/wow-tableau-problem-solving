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


def choose(e, name, values, default=None):
    values = list(values)
    e.add_parameter(name, datatype='string', domain_type='list',
                    default_value=default if default is not None else values[0], allowed_values=values)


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


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'left'})
    if tip:
        e.configure_custom_tooltip(name, tip)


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


W,H,DASH = 800,700,'Home price changes'
INPUT=0
REQUIRED_PARAMS=['WHEN DID YOU PURCHASE?','WHERE DID YOU BUY?']

def prepare(hp,db,target):
    data=sql(db,'''SELECT "Month","Pivot Field Names","Pivot Field Values" FROM @
                   ORDER BY 1,2''')
    dates=sorted({m.to_date() for m,_,_ in data})
    states=sorted({state for _,state,_ in data if state!='US'})
    records=[(m.to_date(),m.to_date().strftime('%B %Y'),state,v,int(m.to_date()==dates[-1]))
             for m,state,v in data]
    write_model(hp,target,'Month:d|Month name:t|Market:t|Index level:n|Last month:i',records)
    return [m.strftime('%B %Y') for m in reversed(dates)],states


def render(e,info):
    months,states=info
    choose(e,'WHEN DID YOU PURCHASE?',months,'January 2009')
    choose(e,'WHERE DID YOU BUY?',states,'CA')
    p='[Parameters].[WHEN DID YOU PURCHASE?]'
    s='[Parameters].[WHERE DID YOU BUY?]'
    e.add_calculated_field('Purchase level','{FIXED [Market] : MAX(IF [Month name]='+p+' THEN [Index level] END)}')
    e.add_calculated_field('Change','[Index level] / [Purchase level] - 1', default_format='p0%;-0%;0%')
    e.add_calculated_field('At purchase','IF [Month name]='+p+' AND [Market]='+s+' THEN 0.0 END')
    e.add_calculated_field('Base month','{FIXED : MIN(IF [Month name]='+p+' THEN [Month] END)}',
                           datatype='date',role='dimension')
    dimension(e,'Line group',"IF [Market]="+s+" THEN 'Selected' ELSEIF [Market]='US' THEN 'United States' ELSE 'Z Other' END")
    e.add_calculated_field('Line weight',"IF [Market]="+s+" THEN 1.2 ELSEIF [Market]='US' THEN 0.85 ELSE 0.08 END")
    dimension(e,'Display change',"IF [Change]>0 THEN '+' ELSE '' END + STR(ROUND([Change]*100,1)) + '%'")
    dimension(e,'End label',"IF [Last month]=1 AND [Line group]<>'Z Other' THEN [Display change] ELSE '' END")
    dimension(e,'Latest summary',"'Relative to '+[Market]+' house prices in '+"+p+
              "+', homes have changed '+[Display change]+'.'")
    active=keep(e,'Selected latest','[Market]='+s+' AND [Last month]=1')
    heading(e,'Price change summary','Latest summary',active,14,color='#316C81')
    dimension(e,'Month shown',p)
    e.configure_chart('Price change summary',mark_type='Text',label='Latest summary',tooltip=['ATTR(Market)','ATTR(Display change)','ATTR(Month shown)'],filters=active)
    e.configure_custom_label('Price change summary',[dict(text='Relative to ',fontsize=13,fontcolor='#555555'),dict(field='ATTR(Market)',bold=True,fontsize=13,fontcolor='#3B6F84'),dict(text=' house prices in ',fontsize=13,bold=True,fontcolor='#3B6F84'),dict(field='ATTR(Month shown)',fontsize=13,bold=True),dict(text=', homes have changed ',fontsize=13,fontcolor='#555555'),dict(field='ATTR(Display change)',fontsize=13,bold=True,fontcolor='#3B6F84')])
    a='Rebased price index'
    x,y,point='EXACTDATE(Month)','MIN(Change)','MIN(At purchase)'
    e.add_worksheet(a)
    dimension(e,'Baseline text',p)
    e.configure_layered_chart(a,columns=[x],rows=[y,point],panes=[
        dict(axis=y,mark_type='Line',detail='Market',size='MIN(Line weight)',color='Line group',
             color_map={'Z Other':'#C0C0C0','United States':'#000000','Selected':'#3B6F84'},
             label='ATTR(End label)',tooltip=['ATTR(Baseline text)','MIN(Base month)','ATTR(Month name)','ATTR(Display change)'],
             mark_style={'size':'0.44','mark-labels-show':'true','mark-labels-line-first':'false',
                         'mark-labels-line-last':'true','mark-labels-cull':'false'}),
        dict(axis=point,mark_type='Circle',detail='Market',tooltip=['ATTR(Month name)'],
             mark_style={'mark-color':'#111111','size':'1.25'})])
    e.configure_custom_tooltip(a,[dict(text='In '),dict(field='Market',bold=True),dict(text=', there has been a '),dict(field='ATTR(Display change)',bold=True),dict(text=' change in the home price index in '),dict(field='ATTR(Month name)'),dict(text=' compared to '),dict(field='ATTR(Baseline text)'),dict(text='.')],pane_index=0)
    e.configure_custom_tooltip(a,[dict(text='Purchase month   '),dict(field='ATTR(Month name)',bold=True)],pane_index=1)
    ref=e.add_reference_line(a,axis_field=x,value_field='MIN(Base month)',scope='per-pane',formula='minimum',label_type='none')
    e.configure_reference_line_style(a,ref.split("'")[1],{'stroke-color':'#898989','stroke-size':'1','line-pattern-only':'dotted'})
    e.set_field_format('Month','*yyyy')
    e.set_field_format('Change','*+0%;-0%;0%')
    clean(e,a,pane_datalabel_style={'color-mode':'match','text-align':'right','font-size':'10','font-weight':'bold'},hide_zeroline=False,hide_gridlines=True,hide_borders=True,
          axis_style={'encodings':[{'field':x,'scope':'cols','class':'0','type':'space','attr':'space','field-type':'quantitative','major-origin':'#1977-01-01#','major-spacing':'5','major-units':'years'}],'per_field':[dict(field=y,scope='rows',attr='title',value=' '),dict(field=point,scope='rows',attr='display',value='false'),
                                  dict(field=x,scope='cols',attr='title',value=' ')]})
    assemble(e,[text('HOW HAS YOUR HOME PRICE CHANGED SINCE YOU PURCHASED?',8,8,784,53,16,'#FFFFFF',
                    style={'background-color':'#3B6F84','padding-left':'14'}),
                control('WHEN DID YOU PURCHASE?',85,70,240),control('WHERE DID YOU BUY?',412,70,196),
                view('Price change summary',61,132,714,45),view(a,8,181,772,478),

                text('SOURCE: FREDDIE MAC',6,665,170,32,8,'#6C7A84'),text('DESIGNED BY: CODEX',277,665,213,32,8,'#6C7A84'),text('INSPIRATION: @HARRIS7CURTIS',557,665,235,32,8,'#6C7A84')])


if __name__ == '__main__':
    build()
