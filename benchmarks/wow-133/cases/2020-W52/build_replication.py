"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from collections import Counter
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


W,H,DASH = 1400,800,'Christmas in the UK charts'
INPUT=0
REQUIRED_PARAMS=["Song 1","Song 2","Song 3"]

def prepare(hp,db,target):
    entries=sql(db,'select "Date","Rank","Song Title","Singer","Christmas","Streams" from @ order by 1,2')
    entries=[(d,r,(t or '[untitled]')+' — '+(a or '[unknown]'),a,h,p) for d,r,t,a,h,p in entries]
    first={};counts=Counter();daily=Counter()
    for d,r,title,artist,flag,streams in entries:
        if flag=='Y':
            first.setdefault((title,d.year),d.to_date().replace(year=2000))
            counts[d]+=1;daily[d]+=streams
    shifts={k:(first[k,2019]-first[k,2020]).days for k,y in first if (k,2019) in first and (k,2020) in first}
    rows=[]
    for d,r,title,artist,flag,streams in entries:
        diff=shifts.get(title)
        msg=(('New in 2020' if d.year==2020 else '2019 only') if flag=='Y' else '') if diff is None else ('Same day' if diff==0 else str(abs(diff))+' days '+('earlier' if diff>0 else 'later'))
        rows.append((str(d.year),d.to_date().replace(year=2000),-r,r,title,artist,flag,int(streams),counts[d],int(daily[d]),msg,str(d)))
    write_model(hp,target,'Season:t|Day:d|Height:i|Rank number:i|Track:t|Artist:t|Festive:t|Streams:i|Songs:i|Plays:i|Arrival:t|Chart date:t',rows)
    return sorted({t for t,y in first})

def render(e,tracks):
    for j,default in enumerate(['All I Want For Christmas Is You',"It\'s Beginning To Look A Lot Like Christmas",'Last Christmas'],1):
        choose(e,'Song '+str(j),tracks,default+' — '+['Mariah Carey','Michael Buble','Wham!'][j-1])
    dimension(e,'Rank key','STR([Rank number])')
    e.add_set('Picked songs','Track',members=[])

    dimension(e,'Highlight',"IF [Track]=[Parameters].[Song 1] THEN 'First' ELSEIF [Track]=[Parameters].[Song 2] THEN 'Second' ELSEIF [Track]=[Parameters].[Song 3] THEN 'Third' ELSEIF [Picked songs] THEN 'Picked' ELSEIF [Festive]='Y' THEN 'Christmas' ELSE 'Other' END")
    e.add_calculated_field('Dot',"IF [Highlight]='Other' THEN 0.07 ELSEIF [Highlight]='Christmas' THEN 0.6 ELSE 2.8 END")
    a='Rank by date';b='Holiday count';c='First appearance'
    for n in [a,b,c]:e.add_worksheet(n)
    e.set_field_format('Height','c0;0;0')
    colors={'Picked':'#712E96','First':'#D42F59','Second':'#137CA6','Third':'#E8971D','Other':'#DFE5E5','Christmas':'#52916D'}
    e.add_calculated_field('Crown','23.0')
    e.configure_layered_chart(a,columns=['EXACTDATE(Day)'],rows=['Season','MIN(Height)','MIN(Crown)'],panes=[
        dict(axis='MIN(Height)',mark_type='Circle',color='Highlight',color_map=colors,size='MIN(Dot)',detail='Rank key',tooltip=['Track','MIN(Rank number)','ATTR(Artist)','MIN(Streams)','ATTR(Chart date)'],mark_style={'size':'0.36'}),
        dict(axis='MIN(Crown)',mark_type='Text',label='MIN(Songs)',tooltip=['ATTR(Chart date)'],mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})])
    e.configure_custom_label(a,[dict(text='★\n',fontcolor='#DF9F00',fontsize=9),dict(field='MIN(Songs)',fontcolor='#614A08',fontsize=7,bold=True)],pane_index=1)
    e.configure_custom_tooltip(a,[dict(field='ATTR(Chart date)',bold=True),dict(text='   Christmas songs   '),dict(field='MIN(Songs)')],pane_index=1)
    e.configure_custom_tooltip(a,[dict(field='ATTR(Track)',bold=True),dict(text='  •  '),dict(field='ATTR(Chart date)'),dict(text='   Rank '),dict(field='MIN(Rank number)'),dict(text='   Streams '),dict(field='MIN(Streams)')],pane_index=0)
    e.configure_chart(b,mark_type='Line',columns=['EXACTDATE(Day)'],rows=['MIN(Songs)'],color='Season',size='MIN(Plays)',tooltip=['ATTR(Chart date)'])
    e.configure_chart(c,mark_type='Text',rows=['Highlight'],label='Arrival',detail='Track',tooltip=['ATTR(Artist)'],color='Highlight',color_map=colors,filters=[dict(column='Highlight',values=['First','Second','Third'])])
    clean(e,a,hide_gridlines=True,hide_zeroline=True,axis_style={'encodings':[dict(field=f,scope='rows',min=-201,max=44,**{'class':'0','type':'space','attr':'space','field-type':'quantitative','range-type':'fixed'},**({'fold':'true','synchronized':'true'} if f=='MIN(Crown)' else {})) for f in ['MIN(Height)','MIN(Crown)']],'per_field':[dict(field='MIN(Height)',scope='rows',attr='title',value='Rank'),dict(field='EXACTDATE(Day)',scope='cols',attr='title',value=' ')]},header_formats=[dict(field='MIN(Crown)',attr='display',value='false')])
    clean(e,b,hide_gridlines=True,axis_style={'per_field':[dict(field='MIN(Songs)',scope='rows',attr='title',value='Songs'),dict(field='EXACTDATE(Day)',scope='cols',attr='title',value=' ')]})
    clean(e,c,hide_axes=True,pane_cell_style={'font-size':'12'})
    assemble(e,[text('Christmas in the UK Top 200',17,7,540,54,22,'#235447',bold=True),text('Daily Christmas songs   /   Line width reflects streams',17,71,567,37,12),view(b,565,4,530,118),view(c,1102,10,283,114,'width'),control('Song 1',18,126,440),control('Song 2',471,126,440),control('Song 3',929,126,452),view(a,12,198,1372,545),text('Stars show the festive count. Pick recordings on the right to highlight in purple.',20,748,760,45,11),box('set_control',795,745,578,52,field='Picked songs',worksheet=a,mode='checkdropdown')])


    e.add_dashboard_set_action(DASH,a,'Picked songs',event_type='on-select',caption='Compare songs',clear_option='exclude-all',single_select=False,selection_mode='assign')
if __name__ == '__main__':
    build()
