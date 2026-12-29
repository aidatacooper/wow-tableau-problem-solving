"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from contextlib import closing
from openpyxl import load_workbook
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter,
                             SqlType, TableDefinition, TableName, Telemetry)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def write_tables(path):
    """Copy the two unjoined tabs of the locked Google Sheets export to Hyper."""
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    row, = [r for r in rows if r['file'] == 'inputs/source.xlsx']
    source = ROOT / row['file']
    if sha256(source.read_bytes()).hexdigest() != row['sha256']:
        raise ValueError('Locked input differs: ' + source.name)

    employees = TableDefinition(TableName('Extract', 'Employees'), [
        TableDefinition.Column('employeeId', SqlType.big_int()),
        TableDefinition.Column('hireDate', SqlType.date()),
        TableDefinition.Column('termDate', SqlType.date()),
    ])
    dates = TableDefinition(TableName('Extract', 'Dates'), [
        TableDefinition.Column('date', SqlType.date()),
    ])
    with closing(load_workbook(source, read_only=True, data_only=True)) as book, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp, Connection(
            hp.endpoint, path, CreateMode.CREATE_AND_REPLACE) as db:
        db.catalog.create_schema('Extract')
        db.catalog.create_table(employees)
        db.catalog.create_table(dates)
        with Inserter(db, employees) as ins:
            for key, hire, term in book['employees'].iter_rows(min_row=2, max_col=3, values_only=True):
                if key is not None:
                    ins.add_row((int(key), hire.date(), term.date() if term else None))
            ins.execute()
        with Inserter(db, dates) as ins:
            for day, in book['dates'].iter_rows(min_row=2, max_col=1, values_only=True):
                if day is not None:
                    ins.add_row((day.date(),))
            ins.execute()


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


W,H,DASH=1000,600,'headcount'

def build():
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        editor=TWBEditor('')
        path = Path(tmp) / 'staff-day.hyper'
        write_tables(path)
        editor.set_hyper_join_connection(
            str(path), left='Employees', right='Dates',
            conditions=[
                {'left': 'hireDate', 'op': '<=', 'right': 'date'},
                {'left': 'termDate', 'op': '>=', 'right': 'date', 'left_if_null': 'today'},
            ],
        )
        render(editor)
        candidate=Path(tmp)/OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name,sha256(OUT.read_bytes()).hexdigest())


def render(e):
    # All daily changes, the dynamic latest-date summary and the marks are native calculations.
    months='January February March April May June July August September October November December'.split()
    long="CASE MONTH([date]) "+' '.join(f"WHEN {k} THEN '{v}'" for k,v in enumerate(months,1))+" END+' '+STR(DAY([date]))+', '+STR(YEAR([date]))"
    def dim(k,f):
        e.add_calculated_field(k,f,datatype='string',role='dimension')
    dim('Calendar',long)
    dim('Latest',"IF [date]={FIXED : MAX([date])} THEN 'Current' ELSE 'Past' END")
    e.add_calculated_field('Headcount','COUNT([employeeId])',default_format='n0')
    delta='COUNT([employeeId])-LOOKUP(COUNT([employeeId]),-1)'
    fmt='*+#,##0;-#,##0;0'
    e.add_calculated_field('Difference',delta,table_calc='Table',default_format=fmt)
    e.add_calculated_field('Volume','ABS('+delta+')',table_calc='Table',default_format='n0')
    e.add_calculated_field('Changed','IF '+delta+'<>0 THEN COUNT([employeeId]) END',table_calc='Table',default_format='n0')
    e.add_calculated_field('Direction',"IF "+delta+"<0 THEN 'Loss' ELSE 'Gain' END",table_calc='Table',datatype='string',role='measure')
    colors={'Gain':'#b4b4b4','Loss':'#f45663'}
    e.set_datasource_color_palette('Direction',colors)
    n='Summary'
    e.add_worksheet(n)
    e.configure_chart(n,'Text',filters=[dict(column='Latest',values=['Current'])],label='Headcount',tooltip=['ATTR(Calendar)'])
    e.configure_custom_label(n,[dict(field='Headcount',bold=True,fontsize=15,fontcolor='#646464'),dict(text=' active employees ',fontsize=11,bold=True,fontcolor='#696969'),dict(text='as of ',fontsize=11,fontcolor='#777777'),dict(field='ATTR(Calendar)',fontsize=11,fontcolor='#777777')])
    clean(e,n,hide_axes=True,hide_borders=True,hide_band_color=True,pane_cell_style={'text-align':'right','vertical-align':'center'},pane_datalabel_style={'text-align':'right','vertical-align':'center'})
    e.configure_custom_tooltip(n,[dict(field='Headcount',bold=True),dict(text=' active employees as of '),dict(field='ATTR(Calendar)')],show_buttons=False)
    x='EXACTDATE(date)';a='Headcount';b='Changed';c='Difference'
    n='Employees'
    e.add_worksheet(n)
    e.configure_layered_chart(n,columns=[x],rows=[a,b],panes=[
        dict(axis=a,mark_type='Line',label=a,tooltip=['ATTR(Calendar)',c],
          mark_style={'size':'0.35','mark-color':'#b4b4b4','line-interpolation':'step','mark-labels-mode':'line-ends',
              'mark-labels-line-first':'false','mark-labels-line-last':'true','mark-labels-cull':'false','mark-labels-show':'true'}),
        dict(axis=b,mark_type='Circle',size='Volume',color='Direction',color_map=colors,tooltip=['ATTR(Calendar)',c,a],
          mark_style={'mark-transparency':'193','has-stroke':'false','mark-labels-show':'false','size':'1'})])
    def tooltip(n,j,summary):
        e.configure_custom_tooltip(n,[dict(field='ATTR(Calendar)',bold=True,fontcolor='#333333'),dict(text='\n')]+
            ([dict(text='Active Employees:    '),dict(field=a,bold=True),dict(text='\nDifference from Previous Day:    ')] if summary else
             [dict(text='Employees Gained/Lost:    ')])+[dict(field=c,bold=True)],pane_index=j,show_buttons=False)
    for j in range(2):tooltip(n,j,True)
    def axis(k,scope,lo,hi,**extra):
        return {'class':'0','field':k,'scope':scope,'type':'space','attr':'space','field-type':'quantitative',
                'range-type':'fixed','min':lo,'max':hi,**extra}
    dates=axis(x,'cols','#2018-02-11 00:00:00#','#2019-02-08 00:00:00#',**{'major-spacing':'1','major-units':'months','major-origin':'#2018-03-01 00:00:00#'})
    def style(axes,vertical,none):
        return dict(encodings=[dates]+axes,per_field=[dict(field=f,scope=scope,attr='title',value=' ') for f,scope in ((x,'cols'),(vertical,'rows'))]+
                    [dict(field=f,scope=scope,attr='display',value='false') for f,scope in none])
    clean(e,n,hide_borders=True,hide_zeroline=True,gridline_style={s:dict(line_visibility='on',stroke_color='#e6e6e6',line_pattern='solid',stroke_size='1')for s in ['cols','rows']},hide_band_color=True,axis_style=style([
        axis(a,'rows',-1,41,**{'major-spacing':'5','major-origin':'0'}),
        axis(b,'rows',-1,41,synchronized='true',fold='true')],a,[(b,'rows')]),
        label_formats=[dict(field=c,attr='text-format',value=fmt),dict(field=x,attr='text-format',value='*mmm-yy')]+[dict(field=f,attr='font-size',value='8') for f in [x,a,b]],
        panes_style=[dict(datalabel_style={'font-size':'8','color-mode':'user','color':'#888888','vertical-align':'center','text-align':'right'}),{}])
    n='Gain or loss';e.add_worksheet(n)
    e.configure_chart(n,'Bar',columns=[x],rows=[c],color='Direction',color_map=colors,tooltip=['ATTR(Calendar)'])
    tooltip(n,0,False)
    clean(e,n,hide_gridlines=True,hide_borders=True,hide_band_color=True,hide_zeroline=False,header_formats=[dict(field=c,attr='width',value='52')],
        label_formats=[dict(field=c,attr='text-format',value=fmt),dict(field=c,attr='font-size',value='8')],
        axis_style=style([axis(c,'rows',-9,9,**{'major-spacing':'5','major-origin':'0'})],c,[(x,'cols')]),pane_mark_style={'size':'0.19'})
    assemble(e,[text(' ',0,0,W,H),text('How has our headcount changed over time?',25,28,418,32,15,'#59636b',bold=True),
        box('text',21,57,280,24,runs=[dict(text='• Employees Gained ',font_size=11,font_color='#aaaaaa'),dict(text='• Employees Lost',font_size=11,font_color='#f45663')]),
        view('Summary',581,29,392,51),view('Employees',3,89,968,353),view(n,0,430,971,115),
        text('designed by: @curtisharris_',22,550,136,26,7,'#536476'),
        text('#WorkoutWednesday2019 Week 4',805,550,176,26,7,'#536476')])


if __name__ == '__main__':
    build()
