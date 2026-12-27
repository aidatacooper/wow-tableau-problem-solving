"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import defaultdict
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


def header(title,sub,w=None):
    return [text(title,16,5,w or W-30,42,18,'#164960',bold=True),text(sub,17,48,w or W-30,33,10,'#486479')]

def money(e,*names):
    for n in names:e.set_field_format(n,'c$#,##0')

def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)


W,H,DASH = 1366,768,'Bivariate map'
INPUT=1
CONNECTION=dict(tables=[dict(name=k) for k in ['Extract','IncomeData','LaborData']],relationships=[dict(left='Extract',right=k,keys=[('FIPS',f)]) for k,f in [('IncomeData','Income key'),('LaborData','Rate key')]])
ACTION_ONLY=["Year"]
REQUIRED_PARAMS=["Year"]

def prepare(hp,db,target):
    from statistics import median,quantiles
    tables={len(db.catalog.get_table_definition(t).columns):db.execute_list_query('select * from '+str(t)) for t in db.catalog.get_table_names('Extract')}
    # Join the original **strings**. The national lookup becomes "00" and does not match fact key "0".
    lookup={sc+cc:(s,c)for cc,s,c,sc in tables[4] if sc and cc}
    inc={k:int(v)for k,v in tables[2] if v is not None and k in lookup}
    annual=defaultdict(dict)
    for y,r,k in tables[3]:
        if k in lookup and r is not None:annual[str(y)][k]=float(r)
    # A year filters the whole analysis. Calculate window statistics across all state/county marks
    # before restricting each map to its own states. Overall KPIs use the fact rows before grouping.
    def describe(measures,combine):
        groups=defaultdict(list)
        for k,v in measures.items():groups[lookup[k]].append(v)
        lo,mid,hi=quantiles([combine(items) for items in groups.values()],n=4,method='inclusive')
        return float(lo),float(hi),float(median(measures.values()))
    income_stats=describe(inc,sum)
    year_stats={y:describe(r,median) for y,r in annual.items()}
    ids=sorted(k for k,(state,county)in lookup.items() if k in inc and state not in ('PR','US') and k[-3:]!='000' and any(k in r for r in annual.values()))
    # Census FIPS 02275 is Wrangell City and Borough. The abbreviated source label
    # "Wrangell Borough" is not geocoded by the current Tableau County role.
    assert lookup['2275']==('AK','Wrangell Borough')
    lookup['2275']=('AK','Wrangell City and Borough')
    write_model(hp,target,'State:t|County:t|FIPS:t',[(*lookup[k],k) for k in ids])
    T=SqlType.text();N=SqlType.double();I=SqlType.big_int()
    with Connection(hp.endpoint,str(target)) as con:
        def add(name,spec,rows):
            table=TableDefinition(TableName('Extract',name),[TableDefinition.Column(k,t) for k,t in spec])
            con.catalog.create_table(table)
            with Inserter(con,table) as data:
                data.add_rows(rows)
                data.execute()
        add('IncomeData',[('Income key',T),('Income',I),('Income low',N),('Income high',N),('Median income',N)],
            [(k,inc[k],*income_stats)for k in ids])
        add('LaborData',[('Rate key',T),('Period',T),('Rate',N),('Rate low',N),('Rate high',N),('Median rate',N)],
            [(k,year,r[k],*year_stats[year])for year,r in sorted(annual.items())for k in ids if k in r])
    return sorted(annual,reverse=True)

def render(e,info):
    choose(e,'Year',info)
    e.set_field_geographic_role('County','county')
    e.set_field_geographic_role('State','state')
    e.set_geocoding_context(country='United States')
    f=keep(e,'Selected','[Period]=[Parameters].[Year]')
    money(e,'Median income')
    for field in ['Income','Income low','Income high']:e.set_field_format(field,'n#,##0')
    for field in ['Rate','Rate low','Rate high','Median rate']:e.set_field_format(field,'n0.0')
    for k in ['Income','Rate']:
        dimension(e,k+' tier',f"IF [{k}]<=[{k} low] THEN 'L' ELSEIF [{k}]<=[{k} high] THEN 'M' ELSE 'H' END")
        dimension(e,k+' band',f"CASE [{k} tier] WHEN 'L' THEN 'lower than the 25th percentile' WHEN 'M' THEN 'between the 25th and 75th percentile' ELSE 'higher than the 75th percentile' END")
    dimension(e,'Class','[Income tier]+[Rate tier]')
    colors=dict(zip('LH MH HH LM MM HM LL ML HL'.split(),['#64ACBE','#627F8C','#574249','#B0D5DF','#AD9EA5','#985356','#E8E8E8','#E4ACAC','#C85A5A']))
    dimension(e,'Inset',"IF [State]='AK' OR [State]='HI' THEN [State] ELSE 'Lower 48' END")
    def token(val,sz=10,it=False):
        return dict(**({'field':val[1:]} if val.startswith('~') else {'text':val}),fontcolor='#153D60',fontsize=str(sz),italic=it)
    for group in ['Lower 48','AK','HI']:
        fields=['ATTR(Period)','AVG(Rate)','AVG(Income)','ATTR(FIPS)']
        lines=[token('~County',11),token(', ',11),token('~State',11),token(' in ',11),token('~ATTR(Period)',11)]
        for k,label in [('Rate','Unemployement Rate'),('Income','Median Household Income')]:
            fields += ['ATTR('+k+' band)','MIN('+k+' low)','MIN('+k+' high)']
            sub='Percentile values'if group=='Lower 48'else'Percentiles'
            unit='$' if k=='Income'else''
            lines.extend([token('\n\n'+label+': '+unit),token('~AVG('+k+')'),
                          token('\nWhen compared to all other counties, this value is '),token('~ATTR('+k+' band)'),
                          token('\n\n'+sub+':\n25th - '+unit,9,True),token('~MIN('+k+' low)',9,True),
                          token('\n75th - '+unit,9,True),token('~MIN('+k+' high)',9,True)])
        chart(e,group,'Map',geographic_field='County',map_fields=['State'],color='Class',color_map=colors,tooltip=fields,filters=f+[dict(column='Inset',values=[group])])
        e.configure_custom_tooltip(group,lines,show_buttons=False)
    e.set_datasource_color_palette('Class',colors)
    dimension(e,'Active year',"IF [Period]=[Parameters].[Year] THEN 'Selected' ELSE 'Year' END")
    e.add_calculated_field('Year position','INT([Period])-1999.0')
    chart(e,'Years','Text',['MIN(Year position)'],[],detail='Period',label='Period',color='Active year',color_map={'Selected':'#C65855','Year':'#384D58'})
    e.set_datasource_color_palette('Active year',{'Selected':'#C65855','Year':'#384D58'})
    clean(e,'Years',hide_axes=True,hide_gridlines=True,disable_tooltip=True)
    dimension(e,'Reset year',"'2019'")
    dimension(e,'Clear text',"'CLEAR'")
    chart(e,'Reset','Text',detail='Reset year',label='Clear text')
    clean(e,'Reset',hide_axes=True,hide_gridlines=True,disable_tooltip=True,pane_cell_style={'font-size':'10','text-align':'center','background-color':'#F0F3F5'})
    heading(e,'Median unemployment','MIN(Median rate)',f,18)
    e.configure_custom_label('Median unemployment',[dict(field='MIN(Median rate)',fontsize=18,bold=True,fontcolor='#153D60')])
    heading(e,'Household income','MIN(Median income)',f,18)
    dimension(e,'KPI year',"[Parameters].[Year]+' Overall Median'")
    heading(e,'Selected period','KPI year',f,10)
    # Tiled geometry keeps legend labels aligned to the nine swatches at Cloud display scale.
    ink='#153D60';muted='#496980';pale='#F3F6F8'
    def row(size,*children):
        return dict(type='container',direction='horizontal',fixed_size=size,children=list(children))
    def col(size,*children):
        return dict(type='container',direction='vertical',fixed_size=size,children=list(children))
    def lbl(value,size,pts=10,bold=False,alignment=0,color=ink):
        return dict(type='text',fixed_size=size,runs=[dict(text=value,font_size=pts,font_color=color,
            font_name='Tableau Bold' if bold else 'Tableau Book',bold=bold,font_alignment=alignment)])
    def gap(size,bg='#FFFFFF'):
        return dict(type='empty',fixed_size=size,style={'background-color':bg})
    def sheet(n,size=None):
        return dict(type='worksheet',name=n,fixed_size=size,show_title=False,fit='entire')
    def swatch(code):
        return col(76,gap(2),row(18,gap(3),gap(70,colors[code]),gap(3)),gap(2))
    legend=col(362,
        row(20,gap(134),lbl('Median Household Income',228,9,True,1)),
        row(20,lbl('Unemployment',134,9,True,1),*[lbl(n,76,9,False,1)for n in ('Low','Medium','High')]),
        *[row(22,lbl(name,134,9,False,1),*[swatch(inc+band)for inc in 'LMH'])for name,band in zip(('High','Medium','Low'),'HML')])
    title=col(789,gap(13),lbl('Can you create a bivariate map?',39,18,True),
        lbl('Choose a year to compare county unemployment with 2018 household income.',29,11,False,0,muted),gap(25))
    reset=col(91,gap(32),sheet('Reset',40),gap(34))
    header_bar=row(106,gap(20),title,reset,gap(85),legend,gap(19))
    timeline=sheet('Years',54)
    panel=col(186,gap(30),lbl('Hover over a county to\ncompare its percentiles.',65,11,False,0,muted),
        gap(46),sheet('Selected period',25),lbl('Unemployment Rate',26,11),
        sheet('Median unemployment',47),gap(12),gap(2,'#153D60'),gap(20),lbl('2018 Overall Median\nHousehold Income',52,11),
        sheet('Household income',47),gap(190),lbl('Source   USDA · ERS',26,9,False,0,muted),gap(20))
    insets=col(190,gap(15),sheet('AK',225),gap(116),sheet('HI',176),gap(76))
    body=row(608,gap(15),panel,gap(9),insets,sheet('Lower 48',966))
    e.add_dashboard(DASH,W,H,layout=col(None,header_bar,timeline,body))
    e.set_active_dashboard(DASH)
    e.add_dashboard_action(DASH,'parameter',source_sheet='Years',source_field='Period',target_parameter='Year',event_type='on-select',caption='Select year',clear_behavior='set-value',clear_value='s:LROOT:2019')
    route(e,'Reset','Reset year','Year')

if __name__ == '__main__':
    build()
