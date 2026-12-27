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


W,H,DASH=1200,500,'pareto'
INPUT=0
REQUIRED_PARAMS=[]


def build():
    path,=inputs()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        e=TWBEditor('')
        e.set_hyper_connection(str(path))
        render(e)
        file=Path(tmp)/OUT.name
        e.save(file)
        file.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())


def render(e):
    product='Product Name'
    amount='SUM(Sales)'
    e.set_field_format('Sales','*"$"#,##0')
    e.add_set('Chosen',product,members=[])
    # Two written fields. The axes use Tableau quick calculations.
    k='RUNNING_SUM(SUM([Sales]))/TOTAL(SUM([Sales]))'
    e.add_calculated_field('Threshold','IF '+k+'>=0.8 AND ('+k+'-SUM([Sales])/TOTAL(SUM([Sales])))<0.8 THEN '+k+' END',table_calc='Table',default_format='p0.00%')
    e.add_calculated_field('Point label','RUNNING_SUM(COUNTD([Product Name]))/TOTAL(COUNTD([Product Name]))',table_calc='Table',default_format='p0.0%')
    x='RUNNINGPERCENT(COUNTD(Product Name), Product Name)'
    y='RUNNINGPERCENT(SUM(Sales), Product Name)'
    n='Pareto';b='Threshold';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=[x],rows=[y,b],
        table_calc_overrides={w:[dict(ordering_type='Field',ordering_field=product)]for w in (b,'Point label')},
        panes=[dict(axis=y,mark_type='Line',detail=product,tooltip=[amount],mark_style={'size':'1.06','mark-color':'#000000','mark-labels-show':'false'}),
               dict(axis=b,mark_type='Circle',detail=product,tooltip=[amount],label='Point label',mark_style={'mark-color':'#000000','has-stroke':'false','size':'2','mark-labels-cull':'false','mark-labels-show':'true'})])
    e.set_computed_sort(n,product,amount,'DESC')
    e.configure_custom_label(n,[dict(text='Approximately ',bold=True,fontsize=9),dict(field='Point label',bold=True,fontsize=9),dict(text=' of products account for 80% of sales',bold=True,fontsize=9)],pane_index=1)
    for i in range(2):
        e.configure_custom_tooltip(n,[dict(field=product,bold=True),dict(text='\nProduct Sales:    '),dict(field=amount,bold=True),dict(text='\n% of Total Sales to Current Mark:    '),dict(field=y,bold=True),dict(text='\n% of Total Products to Current Mark:    '),dict(field=x,bold=True)],pane_index=i,show_buttons=False)
    for j,(field,ratio) in enumerate([(x,.2),(y,.8)]):
        e.add_reference_line(n,axis_field=field,value_field=field,scope='per-table',label_type='none',constant=ratio)
        e.configure_reference_line_style(n,'refline'+str(j),{'stroke-color':'#999999','stroke-size':'1','line-visibility':'on','line-pattern-only':'dotted','fill-above':'#00000000','fill-below':'#00000000'})
    clean(e,n,hide_zeroline=True,hide_borders=True,
        panes_style=[{},dict(datalabel_style={'font-weight':'bold','font-size':'9','text-align':'right','vertical-align':'bottom','color':'#222222','color-mode':'user'})],
        gridline_style={s:dict(line_visibility='on',stroke_color='#eeeeee',line_pattern='dotted',stroke_size='1') for s in ['cols','rows']},
        axis_style={'encodings':[{'field':f,'scope':s,'type':'space','attr':'space','field-type':'quantitative','class':'0','major-origin':'0','major-spacing':'0.1','range-type':'fixed','min':-.052 if s=='cols' else -.009,'max':1.055 if s=='cols' else 1.067} for f,s in [(x,'cols'),(y,'rows')]],
                    'per_field':[dict(field=y,scope='rows',attr='title',value='% of Total Sales'),dict(field=x,scope='cols',attr='title',value='% of Total Products'),dict(field=b,scope='rows',attr='display',value='false')]},
        label_formats=[dict(field=f,attr='font-size',value='8')for f in (x,y)]+[dict(field=amount,attr='text-format',value='*"$"#,##0')],
        header_formats=[dict(field=x,attr='height',value='45'),dict(field=y,attr='width',value='76')])
    listname='Product sales';e.add_worksheet(listname)
    e.configure_chart(listname,'Bar',columns=[amount],rows=[product],sort_descending=amount,sort_field=product,label=product,filters=[dict(column='Chosen',values=['true'])])
    e.configure_custom_label(listname,[dict(field=product,fontsize=9,fontcolor='#222222')])
    e.configure_custom_tooltip(listname,[dict(field=amount)],show_buttons=False)
    clean(e,listname,hide_zeroline=True,hide_borders=True,hide_band_color=True,
          label_formats=[dict(field=product,display='false'),dict(field=amount,attr='font-size',value='8')],
          cell_formats=[dict(field=product,height='20')],
          header_formats=[dict(field=amount,attr='height',value='45')],pane_mark_style={'size':'1.33','mark-color':'#d4d4d4','mark-labels-cull':'false','mark-labels-show':'true'},
          pane_datalabel_style={'text-align':'left','vertical-align':'center','color':'#222222','color-mode':'user','font-size':'9'})
    pad={'padding-'+k:'15' for k in ['left','right','top','bottom']}
    sides={'padding-left':'15','padding-right':'15'}
    def title(label,h,sz):
        return dict(type='text',runs=[dict(text=label,font_size=sz,font_alignment='0',font_color='#263447',bold=(sz==20))],fixed_size=h,style={**sides,'padding-top':'8' if sz==20 else '0','padding-bottom':'0' if sz==20 else '5'})
    panes=[dict(type='worksheet',name=n,fit='entire',show_title=False,style=pad),
           dict(type='worksheet',name=listname,fit='width',show_title=False,style=pad)]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',children=[
        title('What percentage of products make up 80% of sales?',44,20),
        title('Select any portion of the line to see the distribution of sales within the selected products',31,12),
        dict(type='empty',fixed_size=1,style={'background-color':'#cccccc','margin-left':'15','margin-right':'15'}),
        dict(type='container',direction='horizontal',children=panes)]))
    e.set_active_dashboard(DASH)
    e.add_dashboard_set_action(DASH,n,'Chosen',event_type='on-select',caption='List products',clear_option='exclude-all',single_select=False,selection_mode='assign')


if __name__ == '__main__':
    build()
