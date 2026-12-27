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
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH = 750,2350,'Reported justifiable homicides'
INPUT=0
REQUIRED_PARAMS=[]

def prepare(hp,db,target):
    raw=sql(db,'select * from @ order by "White Justified" desc,"Location"')
    rows=[]
    for i,(place,o,w) in enumerate(raw):
        for side,value in enumerate([o,w]):
            for k in range(100):
                rows.append((place,'All cases' if not side else 'White on Black',round(100*value),str(i//2),str(i%2),k%10+side*11,9-k//10,'Justifiable' if k<round(value*100) else 'Other',str(side)+'-'+str(k)))
    write_model(hp,target,'Department:t|Comparison:t|Percent:i|Band:t|Panel:t|Horizontal:i|Vertical:i|Decision:t|Cell:t',rows)
    return raw


def render(e,raw):
    e.add_calculated_field('Justified',"IF [Decision]='Justifiable' THEN 1.0 ELSE 0.0 END")
    e.set_field_format('Justified','p0%')
    e.add_calculated_field('Column in group','[Horizontal] % 11')
    e.add_calculated_field('Caption position','-1.95')
    def stack(ch,vert=True,**kw):
        return dict(type='container',direction='vertical' if vert else 'horizontal',children=ch,**kw)
    def caption(t,h,size,**kw):
        n='Caption '+str(len(items)) if h==32 else ('Main heading' if h==62 else ('Sources' if t.startswith('SOURCE') else 'Inspiration'))
        e.add_worksheet(n)
        e.add_calculated_field(n,chr(39)+t.replace(chr(10),chr(39)+'+CHAR(10)+'+chr(39))+chr(39),datatype='string',role='dimension')
        e.configure_chart(n,mark_type='Text',label=n)
        e.configure_custom_label(n,[dict(text=t,fontsize=size,bold=h==62,fontcolor='#999999' if h==75 else '#252525')])
        clean(e,n,hide_axes=True,disable_tooltip=True,pane_cell_style={'text-align':'left','vertical-align':'center'})
        return dict(type='worksheet',name=n,show_title=False,fit='entire',**({'fixed_size':h} if h!=75 else {'fixed_size':165} if n=='Inspiration' else {}))
    def gap():return dict(type='empty',fixed_size=20)
    items=[]
    order=['Houston','Oakland','Phoenix','Harris County','Los Angeles','Sacramento','Oklahoma City','Philadelphia','Long Beach','San Diego','Dallas','Sacramento County','Fort Worth','Portland','San Francisco','New York']
    assert set(order)=={r[0] for r in raw},[r[0] for r in raw]
    for place in order:
        duo=[]
        for j,k in enumerate(['All cases','White on Black']):
            n=place+(' overall' if not j else ' comparison')
            e.add_worksheet(n)
            x,a,b='AVG(Column in group)','AVG(Vertical)','AVG(Caption position)'
            e.configure_layered_chart(n,columns=[x],rows=[a,b],filters=[dict(column='Department',values=[place]),dict(column='Comparison',values=[k])],panes=[dict(axis=a,mark_type='Square',color='Decision',color_map={'Justifiable':'#CC0000','Other':'#ECECEC'},detail='Cell',tooltip=['MIN(Percent)'],mark_style={'size':'1.65','stroke-color':'#ffffff','has-stroke':'true'}),dict(axis=b,mark_type='Text',label='AVG(Justified)',tooltip=['MIN(Percent)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
            for idx in (0,1):
                e.configure_custom_tooltip(n,[dict(text='Location Name:\t'+place+'\n'+('White' if j else 'Overall')+' Justified:\t'),dict(field='MIN(Percent)',bold=True),dict(text='%')],pane_index=idx)
            e.configure_custom_label(n,[dict(field='AVG(Justified)',bold=True,fontsize=10),dict(text=' were found justified' if not j else ' when a white person\nkilled a black man',fontsize=10)],pane_index=1)
            enc=[{'scope':scope,'field':f,'type':'space','attr':'space','field-type':'quantitative','class':'0','range-type':'fixed','min':lo,'max':9.5} for scope,f,lo in [('cols',x,-.5),('rows',a,-3.5),('rows',b,-3.5)]]
            enc[-1].update(fold='true',synchronized='true')
            clean(e,n,axis_style={'encodings':enc},hide_axes=True,hide_gridlines=True,hide_zeroline=True)
            duo.append(dict(type='worksheet',name=n,fit='entire',show_title=False))
        label=place+(' Sheriff' if 'County' in place else ' police')
        if place=='Houston':label='When Houston police investigated homicides'
        items.append(stack([caption(label,32,11),stack([duo[0],dict(type='empty',fixed_size=10),duo[1]],False)]))
    zones=[caption('Killings of Blacks by Whites Are Far More Likely to Be Ruled\n‘Justifiable’',62,15,bold=True)]
    for j in range(0,16,2):
        if j:zones.append(gap())
        zones.append(stack([items[j],gap(),items[j+1]],False,fixed_size=256))
    zones.append(stack([caption('SOURCE: Marshall Project analysis of F.B.I. data provided by police departments for 1980 to 2014.\nNew York State did not report data after 2006.',75,8),caption('INSPIRATION: The Upshot\nDESIGN BY: @VizWizBI',75,8)],False,fixed_size=75))
    e.add_dashboard(DASH,W,H,layout=stack(zones,style={'padding-left':'15','padding-right':'15','padding-top':'10','padding-bottom':'14'}))
    e.set_active_dashboard(DASH)

if __name__=='__main__':build()
