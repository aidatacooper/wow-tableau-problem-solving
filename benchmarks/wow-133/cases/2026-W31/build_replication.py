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


def heading(e, name, field, filters, size=15, tip=None, color='#374151'):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type='Text', label=field, filters=filters)
    e.configure_custom_label(name, [dict(field=field, fontsize=size, bold=True, fontcolor=color)])
    clean(e, name, hide_axes=True, hide_gridlines=True, disable_tooltip=not tip,
          pane_cell_style={'font-size': str(size), 'text-align':'left'})
    if tip:
        e.configure_custom_tooltip(name, tip)


W,H,DASH=750,900,'kpis'
INPUT=0
REQUIRED_PARAMS=["Select a KPI to Show"]

def build():
    raw, data = inputs()
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        editor = TWBEditor('')
        editor.set_hyper_connection(str(raw), **globals().get('CONNECTION',{}))
        render(editor)
        book=Path(tmp)/OUT.name
        editor.save(book)
        book.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())

def boxtext(value,x,y,w,h,size=11,color='#333333',**opts):
    opts.setdefault("font_alignment","0")
    return box('text',x,y,w,h,runs=[dict(text=value,font_size=size,font_color=color,**opts)])

def render(e):
    par='Select a KPI to Show'
    e.add_parameter(par,datatype='string',domain_type='list',allowed_values=['Sales','Profit','Profit Ratio'],default_value='Sales')
    e.add_calculated_field('Profit Ratio','IF SUM([Sales]) <> 0 THEN SUM([Profit]) / SUM([Sales]) END',default_format='p0.0%')
    e.add_calculated_field('Selected KPI',"CASE [Parameters].[Select a KPI to Show] WHEN 'Sales' THEN SUM([Sales]) WHEN 'Profit' THEN SUM([Profit]) ELSE [Profit Ratio] END",default_format='n#,##0.####')
    e.add_calculated_field('KPI Amount',"IF [Parameters].[Select a KPI to Show] <> 'Profit Ratio' THEN [Selected KPI] END",default_format='c$#,##0')
    e.add_calculated_field('KPI Percentage',"IF [Parameters].[Select a KPI to Show] = 'Profit Ratio' THEN [Profit Ratio] END",default_format='p0.0%')
    for name in ['Sales','Profit']:e.set_field_format(name,'c$#,##0')
    dates='MY(Order Date)'
    e.add_shared_filter(dates,values=['202612'])
    for item in ('Region','Segment'):e.add_shared_filter(item,all_members=True)
    cards=[box('empty',0,0,W,H,style={'background-color':'#ffffff'}),
           boxtext('#WOW2026 W31',24,17,680,36,14,'#233e59'),
           boxtext('Let’s Build an MCP Apps-Ready Dashboard!',24,49,707,50,18,'#172e46',bold=True),
           box('empty',20,113,710,58,style={'background-color':'#f5f5f5'}),
           box('empty',20,270,710,57,style={'background-color':'#f5f5f5'}),
           control(par,25,272,227,51)]
    for j,(name,field) in enumerate(zip(['Sales','Profit','Profit Ratio'],['SUM(Sales)','SUM(Profit)','Profit Ratio'])):
        e.add_worksheet(name)
        e.configure_chart(name,mark_type='Text',label=field)
        e.configure_custom_label(name,[dict(field=field,fontsize=15,bold=True,fontcolor='#333333')])
        clean(e,name,hide_axes=True,hide_borders=True,hide_gridlines=True,disable_tooltip=True,
            pane_cell_style={'font-size':'15','text-align':'left'})
        left=25+237*j
        cards.extend([boxtext(name,left+1,179,221,31,12,'#666666'),view(name,left,207,221,40),
                      box('filter',left,117,227,51,field=[dates,'Region','Segment'][j],worksheet=name,mode='dropdown',show_all=True,values='database')])
    sub='Sub-Category';value='Selected KPI'
    n='KPI by Sub-Category';l='KPI labels'
    money='KPI Amount';pct='KPI Percentage'
    e.add_calculated_field('Metric name','[Parameters].[Select a KPI to Show]',datatype='string',role='dimension')
    tip=[dict(field=sub,bold=True),dict(text='\n'),dict(field='ATTR(Metric name)'),dict(text=': '),dict(field=money,bold=True),dict(field=pct,bold=True)]
    e.add_worksheet(n)
    e.configure_chart(n,mark_type='Bar',rows=[sub],columns=[value],color=value,tooltip=[money,pct,'ATTR(Metric name)'])
    e.set_computed_sort(n,sub,value)
    e.configure_custom_tooltip(n,tip,show_buttons=False)
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_borders=True,hide_band_color=True,hide_zeroline=False,
          header_formats=[dict(field=sub,attr=k,value=v) for k,v in [('width','146'),('font-size','11'),('color','#656565')]],
          label_formats=[dict(field=sub,attr=k,value=v)for k,v in [('font-size','11'),('color','#656565')]],
          color_style=dict(field=value,colors=['#b8def3','#95c5e4','#75a9ce','#5a8bbc','#285581']))
    e.add_worksheet(l)
    e.configure_chart(l,mark_type='Text',rows=[sub],label=money,label_extra=[pct],detail=value,tooltip=['ATTR(Metric name)'],
        label_runs=[dict(field=money,fontsize=11,fontcolor='#383838'),dict(field=pct,fontsize=11,fontcolor='#383838')])
    e.set_computed_sort(l,sub,value)
    e.configure_custom_tooltip(l,tip,show_buttons=False)
    clean(e,l,label_formats=[dict(field=sub,attr='display',value='false')],hide_axes=True,hide_gridlines=True,hide_band_color=True,hide_borders=True,
          pane_cell_style={'text-align':'right','font-size':'11'})
    cards.extend([view(n,22,331,602,453),view(l,630,331,97,453),
        box('text',160,809,470,42,runs=[dict(parameter=par,font_color='#172e46',font_size=12,font_alignment='1')]),
        boxtext('Data: Sample Superstore 2026.2',300,850,427,33,9,'#686868',font_alignment='2')])
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='floating',sizing_mode='range',min_width=650,min_height=800,children=cards))
    e.set_active_dashboard(DASH)

if __name__ == '__main__':
    build()
