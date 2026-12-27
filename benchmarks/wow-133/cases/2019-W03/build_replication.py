"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from cwtwb import TWBEditor
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'outputs/replicated-workbook.twbx'


def extract(source, target, fields, records):
    types = {'s': SqlType.text(), 'd': SqlType.date(), 'n': SqlType.double(), 'i': SqlType.big_int()}
    table = TableDefinition(TableName('Extract', 'Extract'), [TableDefinition.Column(k, types[t]) for k, t in fields])
    with Connection(source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE) as dest:
        dest.catalog.create_schema('Extract')
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(type=kind, absolute=dict(x=round(100000*x/W), y=round(100000*y/H),
                                        w=round(100000*w/W), h=round(100000*h/H)), **opts)


def text(title, x, y, w, h, size=12, color='#253342'):
    return zone('text', x, y, w, h, text=title, font_size=size, font_color=color)


def sheet(name, x, y, w, h):
    return zone('worksheet', x, y, w, h, name=name, show_title=False, fit='entire')


def dashboard(e, zones):
    e.add_dashboard(DASH, W, H, layout=dict(type='container', direction='floating', children=zones))
    e.set_active_dashboard(DASH)


def build():
    lock, = json.loads((ROOT / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = ROOT / lock['file']
    if sha256(path.read_bytes()).hexdigest() != lock['sha256']:
        raise ValueError('Input checksum changed')
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / 'model.hyper'
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'
TEAL = '#009999'
INK = '#253444'


def query(db, fields, tail=''):
    return db.execute_list_query('SELECT ' + fields + ' FROM ' + TABLE + ' ' + tail)


def packed(hp, target, fields, rows):
    extract(hp, target, [(f.split(':')[0], f.split(':')[1] if ':' in f else 's')
                         for f in fields.split('|')], rows)


def param(e, name, default, values):
    e.add_parameter(name, datatype='string', default_value=default,
                    domain_type='list', allowed_values=values)


def control(name, x, y, w=178):
    return zone('paramctrl', x, y, w, 62, parameter=name, mode='compact')


def dim(e, name, formula):
    e.add_calculated_field(name, formula, datatype='string', role='dimension')


def kept(e, test):
    dim(e, 'Visible', 'IF ' + test + ' THEN "Yes" ELSE "No" END')
    return [dict(column='Visible', values=['Yes'])]


def chart(e, name, kind, **kw):
    e.add_worksheet(name)
    e.configure_chart(name, mark_type=kind, **kw)


def style(e, name, **kw):
    opts = dict(hide_gridlines=True, hide_col_field_labels=True, hide_row_field_labels=True,
                hide_zeroline=True, hide_sort_controls=True)
    e.configure_worksheet_style(name, **{**opts, **kw})


def hide(*fields):
    return {'per_field': [dict(field=f, scope=scope, attr='display', value='false')
                          for scope, f in fields]}


def action(e, sheet_name, field, parameter, event='on-select', aggregation='attr'):
    e.add_dashboard_action(DASH, 'parameter', source_sheet=sheet_name,
                           source_field=field, target_parameter=parameter,
                           aggregation=aggregation, event_type=event)


def heading(title, width=None, size=18):
    return text(title, 14, 10, width or W-28, 48, size, TEAL)



from collections import Counter
W, H, DASH = 1000, 900, 'Rugby league'
PALETTE = {'Win':'#000000','Draw':'#b8b8b8','Lose':'#767676','Heading':'#ffffff'}


def model(hp,db,target):
    # A pair of lines per round, one endpoint and the three cumulative series.
    games=defaultdict(list)
    for gid,venue,team,num,outcome in query(db,'*','WHERE "Game ID" IS NOT NULL ORDER BY "Round Number"'):
        games[team].append((num,venue,outcome))
    ranked=sorted(games,key=lambda t:(-sum(g[2]=='Win' for g in games[t]),t))
    records=[]
    for j,team in enumerate(ranked):
        matches=games[team]
        tally=Counter(r for n,v,r in matches)
        base=(team,str(j//3),str(j%3),tally['Win'])
        def pct(side=None):
            c=Counter(r for n,v,r in matches if side is None or v==side)
            return [f'{c[k]/len(matches):.0%}' for k in ('Win','Lose')]
        win,loss=pct();hw,hl=pct('Home');aw,al=pct('Away')
        header=[team+' | ',win,':'+loss,'\nH ',hw,':'+hl,'  | A ',aw,':'+al]
        nohead=['']*len(header)
        records.append((*base,'Heading','Heading','0',-0.18,None,-23.0,None,'',None,None,'',*header))
        for kind in ('Win','Lose','Draw'):
            current=0
            for n,venue,result in matches:
                current+=int(kind==result)
                records.append((*base,kind,kind,f'{n:02}',n,-123+current*1.34,None,n,'',None,current,
                                'Total '+kind+':     '+str(current),*nohead))
        for n,venue,result in matches:
            score={'Win':3,'Draw':2,'Lose':1}[result]
            top=venue=='Home'
            for pos in (0,1):
                h=(-84 if top else -126)+(1 if top else -1)*pos*score*10.43
                records.append((*base,result,'Round'+str(n),str(pos),n,h,h if pos else None,n,venue,score,None,
                                f'Round {n} | {venue} | {result}',*nohead))
    packed(hp,target,'Team|Band|Slot|Wins:i|Result|Stroke|Step|X:n|Y:n|Point:n|Round:i|Venue|Score:i|Running:i|Detail|Name|Win|Loss|Home|Home wins|Home losses|Away|Away wins|Away losses',records)


def render(e):
    captions=['Name','Win','Loss','Home','Home wins','Home losses','Away','Away wins','Away losses']
    for legend,n in enumerate(['Games','Example']):
        e.add_worksheet(n)
        if legend:e.add_calculated_field('Example height','IF ISNULL([Running]) THEN [Y] ELSE -122+[Running]*1.78 END')
        height='MIN(Example height)' if legend else 'MIN(Y)'
        filters=[dict(column='Team',values=['Warrington Wolves'])] if legend else []
        e.configure_layered_chart(n,columns=([] if legend else ['Slot'])+['MIN(X)'],
            rows=([] if legend else ['Band'])+[height,'MIN(Point)'],hide_axes=True,filters=filters,
            panes=[dict(axis=height,mark_type='Line',path='Step',detail='Stroke',color='Result',color_map=PALETTE,
                        tooltip=['Team','ATTR(Detail)','MIN(Round)','MIN(Running)'],mark_style={'size':'0.74'}),
                   dict(axis='MIN(Point)',mark_type='Circle',label=None if legend else 'Name',labels=[] if legend else captions[1:],
                        color='Result',color_map=PALETTE,detail='Stroke',tooltip=['Team','ATTR(Detail)','Venue','MIN(Round)','MIN(Score)'],
                        mark_style={'size':'1','mark-labels-show':'false' if legend else 'true','mark-labels-cull':'false','has-stroke':'false','has-halo':'false'})])
        if not legend:
            e.configure_custom_label(n,[dict(field=f,fontsize=10 if k<3 else 8,fontcolor=['#333333','#000000','#767676'][k%3],
                                            bold=k in [1,4,7],fontname='Tableau Medium') for k,f in enumerate(captions)],pane_index=1)
        for ix in range(2):
            e.configure_custom_tooltip(n,[dict(field='Team',bold=True,fontcolor='#343434'),dict(text='\n'),dict(field='ATTR(Detail)',bold=True)],pane_index=ix,show_buttons=False)
        style(e,n,hide_axes=True,hide_table_dividers=True,hide_borders=True,hide_band_color=True,
            label_formats=[] if legend else [dict(field=f,display='false') for f in ('Band','Slot')],
            panes_style=[{},dict(datalabel_style={'text-align':'left','vertical-align':'center','font-size':'9','color-mode':'user','color':'#333333'})],
            axis_style={'encodings':[{'field':f,'scope':s,'field-type':'quantitative','type':'space','attr':'space','class':'0','range-type':'fixed','min':lo,'max':hi}
                        for f,s,lo,hi in [('MIN(X)','cols',-0.1 if legend else -1.014,31.05 if legend else 32.02),(height,'rows',-167.25,0)]]})
    def tx(a,size=9,color='#575757',bold=False,align='0'):
        return dict(text=a,font_size=size,font_color=color,bold=bold,font_alignment=align)
    def block(x,y,w,h,*runs):
        return zone('text',x,y,w,h,runs=list(runs))
    main='#898989'; body='#525966'
    dashboard(e,[text(' ',0,0,W,H),sheet('Games',8,190,984,669),sheet('Example',650,8,342,159),
        block(5,46,298,25,tx('Rugby League Games 2018',12,main)),
        block(5,71,302,34,tx('HOME V AWAY',20,main,True)),
        block(5,102,299,30,tx('How many home games did each team ',10,main),tx('win',10,'#000000'),tx('?',10,main)),
        block(317,27,325,66,tx('As in most sports a game can be lost, drawn or won. In\nthis we look at the number ',9,body),
              tx('wins',12,'#000000'),tx(', ',9),tx('losses',12,'#767676'),tx(' and ',9),tx('draws',12,'#b8b8b8'),tx('\nfor each home and away game.',9,body)),
        block(317,101,321,48,tx('Line - Running total of number of games won, lost and drawn.',9,body)),
        block(645,10,343,20,tx('TEAM | ',10,'#333333',True),tx('% Win',10,'#000000'),tx(':% Lose',10,'#767676')),
        block(645,29,349,19,tx('H (% Home)',8,'#000000',True),tx(':(% Home (Lose))  | ',8,'#767676'),tx('A (% Away) ',8,'#000000',True),tx(':(% Away (Lose))',8,'#767676')),
        block(637,42,21,58,tx('H\nO\nM\nE',7,'#666666',True,'1')),block(639,118,21,58,tx('A\nW\nA\nY',7,'#666666',True,'1')),
        block(660,169,336,21,tx('ROUND #',9,'#666666',True,'1')),
        block(5,864,326,32,tx('#WorkoutWednesday2019 Week 3',8,body)),
        block(354,864,297,32,tx('Data | Rugby-League',8,body,False,'1')),
        block(720,864,224,32,tx('By: Lorna_Eden',8,body,False,'2')),
        block(950,861,44,32,tx('WoW',9,'#ad5a35',True,'1'))])

if __name__ == "__main__":
    build()
