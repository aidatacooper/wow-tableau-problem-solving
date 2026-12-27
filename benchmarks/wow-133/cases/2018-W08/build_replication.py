"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs' / 'replicated-workbook.twbx'


def inputs():
    rows = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    for row in rows:
        path = ROOT / row['file']
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError('Locked input differs: ' + path.name)
    return [ROOT / r['file'] for r in rows]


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
        editor.set_hyper_connection(str(model_path))
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT.name, sha256(OUT.read_bytes()).hexdigest())


W,H,DASH = 600,500,'Name trends'
INPUT=0
REQUIRED_PARAMS=["Search"]

def prepare(hp,db,target):
    with Connection(hp.endpoint,str(target),CreateMode.CREATE_AND_REPLACE) as out:
        out.catalog.attach_database(ROOT / json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data'][0]['file'],'source')
        out.execute_command('create schema "model"."Extract"')
        out.execute_command('''create table "model"."Extract"."Extract" as
        with b as (select "name" as nm,"sex" as sx,cast("year" as bigint) as yr,cast("n" as bigint) as n from "source"."Extract"."Extract" where "year" between 1950 and 2015),
        g as (select nm,sx,min(min(yr)) over(partition by nm) as firstyear,max(max(yr)) over(partition by nm) as lastyear,max(n) as peak,sum(n) as total from b group by 1,2),
        age as (select distinct yr from b),
        spans as (select g.*,age.yr from g join age on age.yr between g.firstyear and g.lastyear)
        select s.nm as "Given name",s.sx as "Gender",s.yr as "Birth year",cast(cast(s.yr as text)||'-01-01' as date) as "Annual",coalesce(b.n,0) as "Babies",
        case when b.n=s.peak and s.yr=max(case when b.n=s.peak then s.yr end) over (partition by s.nm,s.sx)
        then (case when s.sx='M' then 'Male' else 'Female' end)||'\nPeaking in '||cast(s.yr as text) else '' end as "Peak label",
        case when s.total=max(s.total) over (partition by s.nm) then '2' else '1' end as "Position"
        from spans s left join b on b.nm=s.nm and b.sx=s.sx and b.yr=s.yr
        order by 1,2,3''')

def render(e,info):
    e.add_parameter('Search',datatype='string',domain_type='any',default_value='')
    key='LOWER(TRIM([Parameters].[Search]))'
    exists='{ FIXED : MAX(IF LOWER([Given name])='+key+' THEN 1 ELSE 0 END) }'
    dimension(e,'Wanted',"IF "+exists+"=1 THEN "+key+" ELSE 'rody' END")
    f=keep(e,'Find name','LOWER([Given name])=[Wanted]')
    dimension(e,'Title',"IF "+key+"='' THEN 'Hello! Search for a name above. Here is Rody to start.' ELSEIF "+key+"<>[Wanted] THEN 'Name not found. Here is Rody instead.' ELSE [Given name]+'  /  births by year' END")
    heading(e,'Current name','Title',f,10)
    e.add_calculated_field('Label height',"IF [Peak label]<>'' THEN [Babies]+0.27*{FIXED [Given name]:MAX([Babies])} END")
    for pos in ['1']:
        n='Births '+pos;e.add_worksheet(n)

        e.configure_layered_chart(n,columns=['EXACTDATE(Annual)'],rows=['Position','SUM(Babies)','MIN(Label height)'],panes=[dict(axis='SUM(Babies)',mark_type='Area',color='Gender',color_map={'M':'#F6D431','F':'#36B5A4'}),dict(axis='MIN(Label height)',mark_type='Text',label='ATTR(Peak label)',mark_style={'mark-labels-show':'true','mark-labels-cull':'false'})],filters=f)

        e.set_field_format('Babies','n#,##0');e.set_field_format('Annual','*yyyy')

        e.configure_custom_tooltip(n,[dict(field='Gender'),dict(text=' / '),dict(field='Annual'),dict(text='   Births: '),dict(field='SUM(Babies)')])

        clean(e,n,hide_row_label='Position',axis_style={'encodings':[dict(field='MIN(Label height)',scope='rows',synchronized='true',fold='true',**{'class':'0'})],'per_field':[dict(field='MIN(Label height)',scope='rows',attr='display',value='false') ]+[dict(field='EXACTDATE(Annual)',scope='cols',attr='title',value=' '),dict(field='SUM(Babies)',scope='rows',attr='title',value=' ')]},hide_gridlines=True,hide_col_field_labels=True,hide_row_field_labels=True,pane_datalabel_style={'font-size':'8',"vertical-align":"top","text-align":"center"})

    assemble(e,[text('Is it a trending baby name?',14,5,575,46,21,'#007F80',bold=True),control('Search',16,55,246,60,mode='typein'),text('●  Female',288,62,145,45,12,'#36B5A4',bold=True),text('●  Male',440,62,135,45,12,'#CFAB0F',bold=True),view('Current name',18,119,560,41),view('Births 1',6,166,583,322)])


if __name__ == '__main__':
    build()
