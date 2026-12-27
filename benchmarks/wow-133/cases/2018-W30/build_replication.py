"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter, defaultdict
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
        editor.set_hyper_connection(str(model_path),**globals().get("CONNECTION",{}))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())
def chart(e,n,kind,x=None,y=None,**kw):
    e.add_worksheet(n)
    e.configure_chart(n,mark_type=kind,columns=x or [],rows=y or [],**kw)
    clean(e,n,hide_gridlines=True)
    return n


def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=1100,800,'sales signals'
INPUT=0
REQUIRED_PARAMS=["SELECT A TEST","SELECT A MIDDLE LINE","FILTER TO A SUB-CATEGORY","Hover month","Trend definition"]
ACTION_ONLY=["Hover month","Trend definition"]

def prepare(hp,db,target):
    import statistics as st
    from datetime import datetime
    data=defaultdict(Counter)
    for c,d,v in sql(db,'select "Sub-Category","Order Date","Sales" from @ where extract(year from "Order Date") >= 2016'):
        for k in (c,'(All)'):data[k][str(d)[:7]]+=float(v)
    rows=[]
    for k,series in sorted(data.items()):
        months=sorted(series);y=[series[m] for m in months];sd=st.stdev(y)
        for center,mid in [('MEAN',st.mean(y)),('MEDIAN',st.median(y))]:
            for j,m in enumerate(months):
                i=int(m[5:])+(int(m[:4])-2016)*12
                rows.append((k,center,m,datetime.strptime(m,'%Y-%m').strftime('%b %Y'),datetime.strptime(m,'%Y-%m').strftime('%B %Y'),float(i),y[j],mid,mid-3*sd,mid+3*sd,1.,*[y[j+p] if 0<=j+p<len(y) else None for p in (-3,-2,-1,1,2)]))
    write_model(hp,target,'Group:t|Middle:t|Month:t|Stamp:t|Full month:t|Index:n|Sales:n|Central:n|Lower:n|Upper:n|Dot:n|First:n|Earlier:n|Prior:n|Next:n|Later:n',rows)
    return sorted(data)

def render(e,info):
    bg='#200016';blue='#117D9B';orange='#E0661B';yellow='#C4A726'
    test='SELECT A TEST';middle='SELECT A MIDDLE LINE';sub='FILTER TO A SUB-CATEGORY'
    choose(e,test,['TEST 1 - OUTLIERS','TEST 2 - TREND','TEST 3 - CHANGE'])
    choose(e,middle,['MEAN','MEDIAN']);choose(e,sub,info,'Furnishings')
    choose(e,'Trend definition',['Published chart','Three points'])
    free(e,'Hover month')
    f=keep(e,'Visible','[Group]=[Parameters].['+sub+'] AND [Middle]=[Parameters].['+middle+']')
    dimension(e,'Rule','MID([Parameters].['+test+'],6,1)')
    dimension(e,'Explanation',"CASE [Rule] WHEN '1' THEN 'AN ORANGE DOT WILL APPEAR WHEN A POINT IS MORE THAN 3 STANDARD DEVIATIONS FROM THE MIDDLE LINE.  USE THIS SIGNAL TO IDENTIFY OUTLIERS, ANOMALIES, OR ENTRY ERRORS.' WHEN '2' THEN 'AN ORANGE DOT WILL APPEAR WHEN 3 CONSECUTIVE POINTS ARE TRENDING NEGATIVELY OR POSITIVELY.  THIS SIGNAL MAY REPRESENT A SIGNIFICANT CHANGE IN THE PROCESS.' ELSE 'AN ORANGE DOT WILL APPEAR WHEN 3 CONSECUTIVE POINTS ARE ABOVE OR BELOW THE MIDDLE LINE.  USE THIS SIGNAL TO IDENTIFY A CHANGE, SHIFT, OR INSTABILITY IN THE PROCESS.' END")
    heading(e,'Test description','Explanation',f,11,color='#C7BCC2')
    def check(z,a,b,c):
        return f"(IF [Rule]='2' THEN ([{a}]-[{b}])*([{b}]-[{c}])>0 AND ([Parameters].[Trend definition]='Three points' OR ([{z}]-[{a}])*([{a}]-[{b}])>0) ELSEIF [Rule]='3' THEN ([{a}]>[Central] AND [{b}]>[Central] AND [{c}]>[Central]) OR ([{a}]<[Central] AND [{b}]<[Central] AND [{c}]<[Central]) END)"
    dimension(e,'Result',"IF [Rule]='1' THEN (IF [Sales]<[Lower] OR [Sales]>[Upper] THEN 'Signal' ELSE 'Normal' END) ELSEIF "+check('First','Earlier','Prior','Sales')+" THEN 'Signal' ELSEIF "+check('Earlier','Prior','Sales','Next')+" OR "+check('Prior','Sales','Next','Later')+" THEN 'Part of test pattern' ELSE 'Normal' END")
    e.add_calculated_field('Signal',"IF [Result]='Signal' THEN [Sales] END")
    e.add_calculated_field('Highlighted',"IF [Month]=[Parameters].[Hover month] THEN [Signal] END")
    money(e,'Sales','Central','Lower','Upper','Signal','Highlighted')
    dimension(e,'Flag',"IF [Result]='Signal' THEN 'MEETS TEST CRITERIA' ELSEIF [Result]='Normal' THEN '' ELSE 'PART OF TEST PATTERN' END")
    n='Monthly sales';e.add_worksheet(n)
    x='MIN(Index)';a='MIN(Sales)';b='MIN(Signal)'
    refs=['MIN('+k+')' for k in ['Central','Lower','Upper']]
    e.configure_layered_chart(n,columns=[x],rows=[a,b],filters=f,panes=[dict(axis=a,mark_type='Line',path='Month',tooltip=refs+['ATTR(Full month)'],mark_style={'mark-color':blue,'size':'0.55'}),dict(axis=b,mark_type='Circle',detail='Month',tooltip=['Result','ATTR(Full month)'],label='MIN(Highlighted)',mark_style={'mark-color':orange,'size':'1.04','mark-labels-show':'true','mark-labels-cull':'false'})])
    for j,v in enumerate(refs):
        label=['MIDDLE LINE <Value>','-3 SD','+3 SD'][j]
        ref=e.add_reference_line(n,axis_field=a,value_field=v,formula='min',scope='per-table',label_type='custom',label=label,tooltip=label)
        e.configure_reference_line_style(n,ref.split("'")[1],{'stroke-color':'#766574' if j else '#DBD1D7','line-pattern-only':'dotted','stroke-size':'2','font-size':'8','color':'#E0D9DC','background-color':bg,'text-align':'right' if j==1 else 'left','vertical-align':'bottom' if j==2 else 'top'})
    def scale(field,scope,lo,hi,paired=False):
        return {'field':field,'scope':scope,'attr':'space','type':'space','field-type':'quantitative','class':'0','major-spacing':'1','major-origin':'0','range-type':'fixed','min':lo,'max':hi,**({'synchronized':'true','fold':'true'} if paired else {})}
    axes=scale(x,'cols',-0.8,37.8)
    clean(e,n,axis_style={'encodings':[axes]},hide_axes=True,background_color=bg,hide_gridlines=True,hide_zeroline=True,panes_style=[{},dict(datalabel_style={'color':'#FFFFFF','font-size':'9','vertical-align':'top'})])
    k='Pattern';e.add_worksheet(k)
    dimension(e,'Series label',"'TEST PATTERNS'")
    dot='MIN(Dot)';face='MIN(Inner dot)'
    e.add_calculated_field('Inner dot','[Dot]')
    dimension(e,'Month stamp','[Stamp]+"  "')
    e.set_datasource_color_palette('Result',{'Signal':orange,'Normal':bg,'Part of test pattern':yellow})
    tools=['MIN(Sales)','ATTR(Flag)','ATTR(Stamp)']
    e.configure_layered_chart(k,columns=[x],rows=['Series label',dot,face],filters=f,panes=[dict(axis=dot,mark_type='Circle',detail='Month',tooltip=tools,mark_style={'mark-color':blue,'size':'1.76'}),dict(axis=face,mark_type='Circle',color='Result',detail='Month',tooltip=tools,label='ATTR(Month stamp)',mark_style={'size':'1.53','mark-labels-show':'true','mark-labels-cull':'false'})])
    clean(e,k,label_formats=[dict(field='Series label',attr=k0,value=v0) for k0,v0 in [('font-size','9'),('color','#FFFFFF'),('text-orientation','-90'),('font-weight','bold'),('vertical-align','center')]],header_formats=[dict(field='Series label',attr='width',value='27')],background_color=bg,hide_gridlines=True,hide_axes=True,hide_zeroline=True,axis_style={'encodings':[scale(x,'cols',0.16,37.84),scale(dot,'rows',0,1.25),scale(face,'rows',0,1.25,True)]},panes_style=[{},dict(datalabel_style={'text-orientation':'-90','vertical-align':'bottom','font-size':'9','color':'#FFFFFF'})])
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(field='ATTR(Full month)',bold=True),dict(text=' monthly sales of '),dict(field=b if j else a,bold=True)]+([dict(text='\nSIGNAL',bold=True,fontcolor=orange)] if j else []),pane_index=j)
        e.configure_custom_tooltip(k,[dict(field='ATTR(Stamp)',bold=True),dict(text=' monthly sales of '),dict(field='MIN(Sales)',bold=True),dict(text='\n'),dict(field='ATTR(Flag)',bold=True)],pane_index=j)
    clean(e,'Test description',background_color=bg,pane_cell_style={'wrap':'on','text-align':'left'})
    def words(s,h,size,color='#FBF6FA',align='center',width=None):
        return dict(type='text',runs=[dict(text=s,font_size=size,font_color=color,font_alignment={"left":"0","center":"1","right":"2"}[align],bold=True)],**({'fixed_size':width or h} if width or h else {}))
    def strip(items,h):
        return dict(type='container',direction='horizontal',fixed_size=h,children=items)
    def sheet(k,h):
        return dict(type='worksheet',name=k,fit='entire',show_title=False,fixed_size=h,style={'padding-top':'0','padding-bottom':'2'} if k=='Pattern' else {})
    controls=[dict(type='paramctrl',parameter=k,mode='compact',style={'background-color':bg,'color':'#FFFFFF','padding-left':'5','padding-right':'5','text-align':'center'}) for k in [test,middle,sub]]
    e.add_dashboard(DASH,W,H,layout=dict(type='container',direction='vertical',style={'background-color':bg,'padding-left':'12','padding-right':'12'},children=[
        words('STATISTICAL SIGNALS IN SUPERSTORE SALES',72,15),
        strip(controls,46),
        words('WHAT DOES THE TEST MEAN?',44,10,align='left'),
        sheet('Test description',62),words('MONTHLY SALES',41,11),
        sheet(n,369),sheet('Pattern',122),
        strip([words('●',19,10,orange),words('INDICATES SIGNAL  |',115,8),words('●',19,10,yellow),words('INDICATES PART OF TEST PATTERN',220,8),words('#WORKOUTWEDNESDAY WEEK 30 | BY @ANNUJACKSON',None,8,'#92828D','right')],38)]))
    e.set_active_dashboard(DASH)
    for k in [n,'Pattern']:route(e,k,'Month','Hover month','on-hover')


if __name__ == '__main__':
    build()
