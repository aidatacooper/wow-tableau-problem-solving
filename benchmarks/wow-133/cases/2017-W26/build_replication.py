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


def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH = 1000,800,'UK election'
INPUT=0
REQUIRED_PARAMS=["Select region","Sort panels by","Find constituency"]

def prepare(hp,db,target):
    import csv,math
    fields={'Con':'Con','Lab':'Lab','Ld':'LD','Snp':'SNP'}
    pinned={}
    for code,area,k,p,v,n,t in sql(db,'select "ons_id","region_name","constituency_name","Pivot Field Names","Pivot Field Values","valid_votes","Table Name" from @'):
        pinned[code,t[3:7],p]=(area,k,v,n)
    rows=defaultdict(list)
    changed=set()
    # Union the two House of Commons constituency files, then pivot the party columns.
    # Where the challenge predates a revision, retain its ballot counts.
    for yr,fn in zip(('2015','2017'),[ROOT / o['file'] for o in json.loads((ROOT/'inputs/source-lock.json').read_bytes())['extracted_data'][1:]]):
        with fn.open(encoding='cp1252',newline='') as stream:
            for seat in csv.DictReader(stream):
                code=seat['ONS ID']
                for party,column in fields.items():
                    g,k,archived,total=pinned.pop((code,yr,party))
                    votes=int(seat[column]);ballots=int(seat['Valid votes'])
                    if (votes,ballots)!=(archived or 0,total):
                        changed.add((code,yr))
                        votes,ballots=archived,total
                    if archived is not None:
                        rows[g,k].append((party,yr,votes,ballots,code))
    assert len(changed)==5 and not pinned
    sorts=['Consituency Name','Highest Con','Highest Lab','Highest LD','Highest SNP','Highest Share all parties']
    regions=sorted({g for g,k in rows})
    data=[]
    for g in regions:
        names=sorted(k for area,k in rows if area==g)
        cols=round(math.sqrt(len(names)))
        scores={k:{p:v/n for p,y,v,n,_ in rows[g,k] if y=='2017'} for k in names}
        orders=[]
        for mode in ['Name','Con','Lab','Ld','Snp','Highest']:
            def score(k):return max(scores[k].values(),default=-1) if mode=='Highest' else scores[k].get(mode,-1)
            orders.append({k:j for j,k in enumerate(sorted(names,key=score,reverse=True))})
        for k in names:
            for p,y,v,n,code in rows[g,k]:
                data.append((k,g,p,y,v,n,*[order[k] for order in orders],cols,code))
    write_model(hp,target,'District:t|Area:t|Party:t|Year label:t|Votes:i|Ballots:i|RName:i|RCon:i|RLab:i|RLd:i|RSnp:i|RHighest:i|Grid:i|ONS:t',data)
    return regions,sorts

def render(e,info):
    first,query,order='Select region','Find constituency','Sort panels by'
    choose(e,first,info[0],'South East');choose(e,order,info[1]);free(e,query)
    f=keep(e,'Selected','[Area]=[Parameters].[Select region]')
    ranks=['RName','RCon','RLab','RLd','RSnp','RHighest']
    e.add_calculated_field('Position',"CASE [Parameters].[Sort panels by] "+' '.join("WHEN '"+t+"' THEN ["+k+"]" for t,k in zip(info[1],ranks))+" END")
    dimension(e,'Across',"RIGHT('00'+STR(INT([Position])%[Grid]),2)")
    dimension(e,'Down',"RIGHT('00'+STR(INT([Position]/[Grid])),2)")
    e.add_calculated_field('Share','FLOAT([Votes])/[Ballots]',default_format='p0.0%')
    e.add_calculated_field('Election year','FLOAT([Year label])',default_format='n0')
    for year in ['2015','2017']:
        e.add_calculated_field('Start '+year,'IF [Position]<[Grid] THEN '+year+'.0 END',default_format='n0')
        e.add_calculated_field('Year '+year,year+'.0',default_format='n0')
    dimension(e,'Party caption',"IF [Party]='Snp' THEN 'SNP' ELSE [Party] END")
    dimension(e,'Party focus',"IF LEN(TRIM([Parameters].[Find constituency]))=0 OR CONTAINS(LOWER([District]),LOWER(TRIM([Parameters].[Find constituency]))) THEN [Party caption] ELSE 'Other '+[Party caption] END")
    dimension(e,'Year party',"[Year label]+' '+[Party caption]")
    pal={'Con':'#4E79A7','Lab':'#E15759','Ld':'#F28E2B','SNP':'#EDC948'}
    e.set_datasource_color_palette('Party focus',{**pal,**{'Other '+k:'#E2E2E2' for k in pal}})
    n='Vote share';e.add_worksheet(n)
    x='MIN(Election year)';a='MIN(Share)'
    args=dict(color='Party focus',detail='District')
    tools=['ATTR(Year party)','ATTR(Party caption)','MIN(Votes)','MIN(Ballots)']+['MIN('+name+' '+y+')' for name in ('Start','Year') for y in ('2015','2017')]
    e.configure_layered_chart(n,columns=['Across',x],rows=['Down',a],filters=f,panes=[
        dict(axis=a,mark_type='Line',path='Year label',tooltip=tools,mark_style={'size':'1.0','mark-markers-mode':'all'},**args)])
    e.configure_custom_tooltip(n,[dict(field='District',bold=True),dict(text='\nIn '),dict(field='ATTR(Year party)'),dict(text=' gained '),dict(field=a,bold=True),dict(text=' of the vote')],pane_index=0)
    for kind in ('Year','Start'):
        for formula,yr in [('min','2015'),('max','2017')]:
            field='MIN('+kind+' '+yr+')'
            r=e.add_reference_line(n,axis_field=x,value_field=field,scope='per-cell',formula=formula,label_type='none' if kind=='Year' else 'value',tooltip='')
            e.configure_reference_line_style(n,r.split("'")[1],{'line-pattern-only':'solid' if kind=='Year' else 'none','stroke-color':'#BDBDBD' if kind=='Year' else '#00000000','stroke-size':'1','text-align':'right' if formula=='min' else 'left','vertical-align':'top','font-size':'9','color':'#808080'})
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_table_dividers=False,
        table_dividers=[dict(scope='rows',line_pattern_only='solid',line_visibility='on',stroke_color='#C7C7C7',div_level='1'),dict(scope='cols',line_visibility='off')],
        axis_style={'encodings':[{'field':x,'scope':'cols','min':2014.91,'max':2017.09,'range-type':'fixed','field-type':'quantitative','type':'space','attr':'space','class':'0'}]},
        label_formats=[dict(field=k,attr='display',value='false') for k in ['Across','Down']])
    legend=[]
    e.add_calculated_field('Great Britain',"[Parameters].[Select region]<>'Northern Ireland'",datatype='boolean',role='dimension')
    for j,(k,c) in enumerate(pal.items()):
        extra={}
        if k in ('Lab','Ld'):
            extra={'visibility':dict(field='Great Britain',initially_visible=True)}
        if k=='SNP':
            e.add_calculated_field('SNP in Scotland',"[Parameters].[Select region]='Scotland'",datatype='boolean',role='dimension')
            extra={'visibility':dict(field='SNP in Scotland',initially_visible=False)}
        legend.append(box('text',743+48*j,60,60 if j==3 else 53,32,runs=[dict(text='■ ',font_color=c,font_size=15),dict(text=k,font_color='#333333',font_size=9)],**extra))
    assemble(e,[text(' ',0,0,W,H,1),view(n,8,106,979,680),
        box('text',2,3,977,43,runs=[dict(text='UK General Election 2017: Interactive Full Constituency Results',font_alignment='0',font_size=18,font_name='Tableau Light',font_color='#333333')]),
        control(first,7,47,242,49),control(query,257,47,239,49,mode='typein'),control(order,502,47,239,49),
        text('Party',740,43,54,29,9),*legend])


if __name__ == '__main__':
    build()
