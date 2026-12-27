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


W,H,DASH = 800,1000,'Converging Sankey'
INPUT=0
REQUIRED_PARAMS=['Region','Ship mode']

CATS=['Furniture','Office Supplies','Technology']
def prepare(hp,db,target):
    data=sql(db,'select "Region","Ship Mode","Category","Profit" from @')
    info=[['All']+sorted(set(x[j] for x in data)) for j in range(2)]
    rows=[(r,m,c,p,None,None,None,None,None,None,None) for r,m,c,p in data]
    for c in CATS+['Overall']:
        parts=[('Pool',65,70),('Merge',70,93),('Net',93,97)] if c=='Overall' else [('Link',34,65),('Strip',30,34),('Cancel',30,9),('Net',9,5)]
        for part,start,end in parts:
            for sign in (['Net'] if part=='Net' else ['Gain','Loss']):
                for j in range(82):
                    side=int(j>=41);t=(81-j if side else j)/40
                    rows.append((None,None,c,None,part,sign,c+' '+part+' '+sign,str(j).zfill(3),side,t,start+(end-start)*t))
    write_model(hp,target,'Area:t|Shipping:t|Category:t|Value:n|Part:t|Direction:t|Band:t|Step:t|Side:i|T:n|Height:n',rows)
    return info

def render(e,info):
    choose(e,'Region',info[0]);choose(e,'Ship mode',info[1])
    f=keep(e,'Paths','NOT ISNULL([Part])')
    def calc(k,formula):e.add_calculated_field(k,formula)
    calc('Included',"IF ([Parameters].[Region]='All' OR [Area]=[Parameters].[Region]) AND ([Parameters].[Ship mode]='All' OR [Shipping]=[Parameters].[Ship mode]) THEN [Value] ELSE 0 END")
    for j,c in enumerate(CATS):
        for k,op in [('G',''),('L','-')]:
            calc(k+str(j),"{ FIXED : SUM(IF [Category]='"+c+"' THEN MAX(0.0,"+op+"[Included]) ELSE 0.0 END) }")
        calc('N'+str(j),f'[G{j}]-[L{j}]')
    for k in ['L','G']:
        calc('Total '+k,'+'.join(f'[{k}{j}]' for j in range(3)))
        calc(k+' value','CASE [Category] '+ ' '.join(f"WHEN '{c}' THEN [{k}{j}]" for j,c in enumerate(CATS))+' ELSE [Total '+k+'] END')
    calc('Balance','[G value]-[L value]')
    for j,c in enumerate(CATS):
        calc('Precedes '+str(j),f"IF [N{j}]<[Balance] OR ([N{j}]=[Balance] AND '{c}'<[Category]) THEN 1 ELSE 0 END")
    calc('Unit','94.0/([Total G]+[Total L])')
    for k in ['L','G']:
        calc(k+' prefix','[Unit]*('+'+'.join(f'[Precedes {j}]*[{k}{j}]' for j in range(3))+')')
    calc('Origin','[L prefix]+[G prefix]+3*([Precedes 0]+[Precedes 1]+[Precedes 2])')
    calc('Net start',"IF [Category]='Overall' THEN (94-ABS([Balance])*[Unit])/2 ELSE [Origin]+MIN([G value],[L value])*[Unit] END")
    dimension(e,'Sign',"IF [Direction]='Net' THEN (IF [Balance]<0 THEN 'Loss' ELSE 'Gain' END) ELSE [Direction] END")
    calc('Amount',"IF [Part]='Net' THEN ABS([Balance]) ELSEIF [Sign]='Loss' THEN [L value] ELSE [G value] END")
    calc('Block',"IF [Sign]='Loss' THEN [Origin] ELSE [Origin]+[L value]*[Unit] END")
    calc('Pool start',"IF [Sign]='Loss' THEN 0 ELSE [Total L]*[Unit] END")
    calc('Full width','[Amount]*[Unit]')
    calc('Net width',"IF [Sign]='Loss' THEN MAX(0.0,-[Balance])*[Unit] ELSE MAX(0.0,[Balance])*[Unit] END")
    calc('Head',"IF [Part]='Net' THEN [Net start] ELSEIF [Category]='Overall' THEN [Pool start] ELSE [Block] END")
    calc('Tail',"IF [Part]='Link' THEN [Pool start]+(IF [Sign]='Gain' THEN [G prefix] ELSE [L prefix] END) ELSEIF [Part]='Cancel' OR [Part]='Merge' THEN [Net start]+(IF [Sign]='Gain' THEN MAX(0.0,-[Balance])*[Unit] ELSE 0 END) ELSE [Head] END")
    calc('From X','[Head]+[Side]*[Full width]')
    calc('To X',"[Tail]+[Side]*(IF [Part]='Merge' OR [Part]='Cancel' THEN [Net width] ELSE [Full width] END)")
    calc('Curve','[T]*[T]*(3-2*[T])')
    calc('Across','[From X]+([To X]-[From X])*[Curve]')
    calc('Net',"IF [Part]='Net' AND [Step]='000' THEN [Balance] END")
    calc('Category center',"[Net start]+ABS([Balance])*[Unit]/2")
    calc('Gain or loss',"IF [Step]='000' AND [Part]='Pool' THEN [Amount] END")
    money(e,'Amount','Net','Gain or loss')
    n='Profit flows';e.add_worksheet(n)
    e.configure_layered_chart(n,columns=['MIN(Across)'],rows=['MIN(Height)'],panes=[dict(axis='MIN(Height)',mark_type='Polygon',path='Step',detail='Band',color='Sign',color_map={'Gain':'#91CBF7','Loss':'#FFCA91'},tooltip=['ATTR(Category)','MIN(Amount)','MIN(To X)','MIN(From X)'])],filters=f)
    def axis(k,scope='cols',a=0,b=100):
        return {'field':'MIN('+k+')','scope':scope,'type':'space','attr':'space','class':'0','field-type':'quantitative','range-type':'fixed','min':a,'max':b}
    clean(e,n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,axis_style={'encodings':[axis('Across'),axis('Height','rows',5,97)]})
    calc('Strip midpoint','[Origin]+([L value]+[G value])*[Unit]/2')
    calc('Pool midpoint','[Pool start]+[Full width]/2')
    chart(e,'Divisions','Text',['MIN(Strip midpoint)'],[],label='Category',filters=f+keep(e,'At strip',"[Part]='Strip'"))
    clean(e,'Divisions',hide_axes=True,hide_gridlines=True,background_color='#ECEAE8',axis_style={'encodings':[axis('Strip midpoint')]})
    e.configure_custom_tooltip(n,[dict(field='ATTR(Category)',bold=True),dict(text='   •   '),dict(field='Sign'),dict(text='   /   '),dict(field='MIN(Amount)',bold=True)])
    e.set_datasource_color_palette('Sign',{'Gain':'#91CBF7','Loss':'#FFCA91'})
    chart(e,'Totals','Text',['MIN(Pool midpoint)'],[],label='SUM(Gain or loss)',color='Sign',filters=f+keep(e,'Top bar',"[Part]='Pool'"),color_map={'Gain':'#91CBF7','Loss':'#FFCA91'})
    e.configure_custom_label('Totals',[dict(field='Sign',bold=True),dict(text='  '),dict(field='SUM(Gain or loss)',bold=True)])
    clean(e,'Totals',hide_axes=True,hide_gridlines=True,axis_style={'encodings':[axis('Pool midpoint')]})
    chart(e,'Profit','Text',['MIN(Category center)'],[],label='SUM(Net)',detail='Category',filters=f+keep(e,'Bottom',"[Part]='Net' AND [Category]<>'Overall'"))
    e.configure_custom_label('Profit',[dict(field='Category',bold=True),dict(text='\nNet Profit\n',fontcolor='#777777'),dict(field='SUM(Net)',bold=True,fontcolor='#1979BC')])
    clean(e,'Profit',hide_axes=True,hide_gridlines=True,axis_style={'encodings':[axis('Category center')]})
    heading(e,'Overall profit','SUM(Net)',f+keep(e,'Overall filter',"[Category]='Overall'"),17)
    assemble(e,[text('#WOW2026 W47   |   Let’s Build a Converging Sankey!',8,4,785,49,18,'#3A3A3A',bold=True),control('Ship mode',14,57,181),control('Region',211,54,174),text('Net profit',307,119,180,31,12,'#2978BA',bold=True),view('Overall profit',340,150,150,40),view(n,15,190,770,658),view('Totals',15,378,770,42),view('Divisions',15,638,770,34),view('Profit',15,859,770,90),text('Sample Superstore    /    Gains and losses by category',15,964,770,31,9,'#868686')])


if __name__ == '__main__':
    build()
