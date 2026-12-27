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


def route(e,sheet,field,param,event='on-select'):
    e.add_dashboard_action(DASH,'parameter',source_sheet=sheet,source_field=field,target_parameter=param,event_type=event,caption='Change '+param)

def free(e,p,default=''):
    e.add_parameter(p,datatype='string',domain_type='any',default_value=default)


W,H,DASH=800,700,'footprint'
INPUT=0
REQUIRED_PARAMS=["Nation","Basis","Hover year"]

def prepare(hp,db,target):
    g=defaultdict(dict)
    for c,y,k,v in sql(db,'select country,year,record,total from @'):
        g[c,int(y)][k]=v
    rows=[]
    for (c,y),z in g.items():
        for mode,k in [('Production','EFProdPerCap'),('Consumption','EFConsPerCap')]:
            a=z.get('BiocapPerCap');b=z.get(k)
            if a is None or b is None:continue
            rows.append((c,str(y),y,mode,float(a),float(b),float(max(a,b)),float(min(a,b)),float(a-b),'Reserve' if a>=b else 'Deficit'))
    expanded=[]
    lookup={(r[0],r[3],r[2]):r for r in rows}
    for r in rows:
        c,year,y,t,u,v,_,_,gap,col=r
        for tr,val in [('Capacity',u),('Footprint',v)]:
            expanded.append((*r,float(y),val,None,tr,'axis',year))
        # Use one polygon per closest year and sign. A narrow overlap across
        # midpoint seams avoids antialiasing gaps. Never overlap at a crossing.
        segs=defaultdict(list)
        for d in (-1,1):
            nxt=lookup.get((c,t,y+d))
            if not nxt:continue
            cuts=[0.,.535]
            if gap*nxt[8]<0:
                cross=gap/(gap-nxt[8])
                if cross<.535:cuts.insert(1,cross)
            for idx,(a,b) in enumerate(zip(cuts,cuts[1:])):
                color='Reserve' if gap+(nxt[8]-gap)*(a+b)/2>=0 else 'Deficit'
                ch=year+('0' if idx==0 else ('1' if d>0 else '2'))
                for dd in [a,b]:
                    segs[ch,color].append((y+d*dd,u+dd*(nxt[4]-u),v+dd*(nxt[5]-v)))
        for (ch,color),data in segs.items():
            edge=sorted(set(data))
            for j,(xx,yy) in enumerate([(z[0],z[1]) for z in edge]+[(z[0],z[2]) for z in edge[::-1]]):
                expanded.append((*r[:-1],color,xx,None,yy,'Fill',ch,str(j)))
    write_model(hp,target,'Country:t|Year key:t|Year number:i|Type:t|Capacity:n|Footprint:n|Top value:n|Base value:n|Balance:n|Result:t|Time:n|Level:n|Height:n|Trace:t|Block:t|Order:t',expanded)
    return sorted(set(r[0] for r in rows))

def render(e,info):
    choose(e,'Nation',info,'Mexico')
    names={'Production':'Ecological Footprint of Production (EFP)','Consumption':'Ecological Footprint of Consumption (EFC)'}
    choose(e,'Basis',list(names.values()))
    dimension(e,'Choice',"IF CONTAINS([Parameters].[Basis],'Production') THEN 'Production' ELSE 'Consumption' END")
    free(e,'Hover year','2014')
    s='[Country]=[Parameters].[Nation] AND [Type]=[Choice]'
    f=keep(e,'Scope',s)
    pal={'Reserve':'#669933','Deficit':'#ff6666'}
    status={'Reserve':'#669933','Deficit':'#e03540'}
    e.set_field_format('Year number','n0')
    e.set_field_format('Time','n0')
    for k in ['Capacity','Footprint']:e.set_field_format(k,'n#,##0.00')
    e.set_field_format('Balance','n+#,##0.00;-#,##0.00')
    dimension(e,'Heading',"'Biocapacity vs. Ecological Footprint of '+[Choice]+IF [Choice]='Production' THEN ' (EFP)' ELSE ' (EFC)' END")
    dimension(e,'Selected',"IF { FIXED [Country],[Type] : MAX(IF [Year key]=[Parameters].[Hover year] THEN 1 ELSE 0 END)}=1 THEN [Parameters].[Hover year] ELSE STR({FIXED [Country],[Type] : MAX([Year number])}) END")
    read=keep(e,'Selected year',s+" AND [Year key]=[Selected] AND [Trace]='Capacity'")
    dimension(e,'Subtitle',"[Country]+' ('+[Year key]+')'")
    dimension(e,'Mode',"[Choice]+IF [Choice]='Production' THEN ' (EFP)' ELSE ' (EFC)' END")
    dimension(e,'Kind',"IF [Balance]>=0 THEN 'Reserve (+)' ELSE 'Deficit (-)' END")
    def card(sheet,fields,runs,filters=read,by=None):
        e.add_worksheet(sheet)
        marks=dict(color=by,color_map=status) if by else {}
        e.configure_chart(sheet,mark_type='Text',label=fields[0],tooltip=fields[1:],filters=filters,**marks)
        e.configure_custom_label(sheet,runs)
        clean(e,sheet,hide_axes=True,hide_band_color=True,hide_gridlines=True,hide_borders=True,disable_tooltip=True,
          pane_cell_style={'text-align':'center','vertical-align':'center'},pane_datalabel_style={'text-align':'center','vertical-align':'center',**({'color-mode':'match'} if by else {})})
    card('Comparison',['Heading'],[dict(field='Heading',fontsize=18,bold=True,fontcolor='#535353')],f)
    card('SubTitle',['Subtitle'],[dict(field='Subtitle',fontsize=21,bold=True,fontcolor='#535353')])
    newline=dict(text='\n')
    for key,name,c in [('Capacity','Bio','#59a14f'),('Footprint','EF','#e34242'),('Balance','Var',None)]:
        m='MIN('+key+')'
        fields=[m]
        if key=='Capacity':
            runs=[newline,dict(text='Biological Capacity'),newline,dict(text='Per Capita')]
        elif key=='Footprint':
            fields.append('Mode')
            runs=[dict(text='Ecological Footprint'),newline,dict(field='Mode'),newline,dict(text='Per Capita')]
        else:
            fields.append('Kind')
            runs=[newline,dict(text='Biocapacity Per Capita'),newline,dict(field='Kind',bold=True)]
        runs+=[newline,dict(field=m,fontsize=24,bold=True),newline,dict(text='gha')]
        runs=[dict({'fontsize':10,**({'fontcolor':c} if c else {})},**row) if row!=newline else row for row in runs]
        card(name,fields,runs,by='Result' if key=='Balance' else None)
    n='Reserve or deficit';e.add_worksheet(n)
    a,b,x='MIN(Height)','MIN(Level)','MIN(Time)'
    e.add_calculated_field('Focus point',"IF [Year key]=[Selected] AND [Trace]<>'Fill' THEN 1 END")
    e.set_field_format('Focus point','n"●"')
    e.configure_layered_chart(n,columns=[x],rows=[a,b],filters=f,panes=[
        dict(axis=a,mark_type='Polygon',path='Order',detail='Block',detail_extra=['Year key'],tooltip=['MIN(Capacity)','MIN(Footprint)','MIN(Balance)'],color='Result',color_map=pal,mark_style={'mark-transparency':'255','has-stroke':'false'}),
        dict(axis=b,mark_type='Line',label='MIN(Focus point)',path='Year key',color='Trace',color_map={'Footprint':'#cc3333','Capacity':'#336600','Fill':'#ffffff'},tooltip=['MIN(Capacity)','MIN(Footprint)','MIN(Balance)'],mark_style={'size':'1.35','mark-labels-show':'true','mark-labels-cull':'false','has-halo':'false'})])
    e.configure_custom_label(n,[dict(field='MIN(Focus point)',fontsize=6,fontcolor='#090909')],pane_index=1)
    for i in [0,1]:e.configure_custom_tooltip(n,[dict(text='Year ',bold=True,fontsize=13),dict(field='Year key',bold=True,fontsize=13)],pane_index=i)
    clean(e,n,axis_style={'encodings':[{'field':x,'scope':'cols','type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':1961,'max':2014,'major-spacing':5,'major-origin':1970}],
        'per_field':[dict(field=z,scope='rows',attr='display',value='false') for z in [a,b]]+[dict(field=x,scope='cols',attr='title',value='')]},
        panes_style=[{},dict(pane_datalabel_style={'text-align':'center','vertical-align':'center'})],hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_band_color=True,label_formats=[dict(field=x,text_format='n0')])
    def word(s,x,y,w,h,sz,c='#333333',bold=False):
        return box('text',x,y,w,h,runs=[dict(text=s,font_size=sz,font_color=c,font_alignment='1',bold=bold)])
    def dropdown(name,caption,x):
        return [box('text',x,77,263,20,runs=[dict(text=caption,font_size=9,font_color='#444444',font_alignment='0')]),box('paramctrl',x,98,278,26,parameter=name,mode='compact',show_title=False)]
    def source(k,title,x,w):
        return box('text',x,670,w,30,style={'background-color':'#ebebeb'},runs=[dict(text=k+' ',font_size=9,font_color='#cc3333',bold=True,font_alignment='0'),dict(text=title,font_size=9,font_color='#353535',font_alignment='0')])
    assemble(e,[text(' ',0,0,W,H,1),word('Coloring between the lines',0,1,800,40,20,'#141414',True),view('Comparison',0,39,800,38),
        *dropdown('Nation','Select Country',119),*dropdown('Basis','Select Type of Ecological Footprint',405),
        view('SubTitle',0,124,800,47),view('Bio',24,175,208,132),word('−',231,225,39,64,28),
        view('EF',270,175,254,132),word('=',525,225,39,64,27),view('Var',564,175,222,132),view(n,0,318,800,342),
        word('Hover over a Year to filter',285,572,230,32,9,'#666666'),
        source('DESIGN','Rosario Gauna | @rosariogaunag',0,309),source('SOURCE','Global Footprint Network (Data used in Makeover Monday 2018 W17)',309,491)])
    e.add_dashboard_action(DASH,'parameter',source_sheet=n,source_field='Year key',target_parameter='Hover year',event_type='on-hover',caption='Read selected year',aggregation='min')


if __name__ == '__main__':
    build()
