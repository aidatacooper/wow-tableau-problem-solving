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
                info = model(hp, db, target)
        editor = connect(target)
        render(editor, info)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e

TABLE = '"Extract"."Extract"'


def unclutter(e, name, **style):
    e.configure_worksheet_style(name, hide_col_field_labels=True, hide_row_field_labels=True,
                                hide_table_dividers=True, hide_sort_controls=True, **style)


W, H, DASH = 450, 800, 'Pitch by pitch'
COLORS = {'Ball':'#91aec3','Strike':'#7991aa','Out':'#56667d','On Base':'#2a907e','Run Scored':'#da6641'}


def model(hp, db, target):
    from collections import Counter
    counters = Counter()
    records = []
    for player,pitch,ab,balls,batter,dt,desc,inning,pdesc,pitcher,club,guid,speed,strikes,kind in db.execute_list_query(
            f'SELECT * FROM {TABLE} ORDER BY "ab_id","ab_count"'):
        counters[inning] += 1
        category = {'In play, run(s)':'Run Scored','In play, no out':'On Base',
                    'In play, out(s)':'Out'}.get(pdesc, {'B':'Ball','S':'Strike'}.get(kind,kind))
        records.append((f'{inning:02}', counters[inning], player, category, 1 if club=='cle' else -1,
                        'Cleveland' if club=='cle' else 'Chicago', f'{balls}-{strikes}', speed,
                        desc if kind=='X' else pdesc, f'{ab}:{pitch}:{guid}'))
    extract(hp,target,[('Inning','s'),('Pitch','i'),('Pitcher','s'),('Play','s'),('Side','i'),
                       ('Pitching team','s'),('Count','s'),('Speed','n'),('Outcome','s'),('Play ID','s')],records)


def render(e,_):
    n='Game seven pitches';e.add_worksheet(n)
    def dim(k,expr):e.add_calculated_field(k,expr,datatype='string',role='dimension')
    dim('Frame',"'Inning'")
    dim('Pitch result',"IF [Play]='Ball' OR [Play]='Strike' THEN [Play] ELSE 'In Play' END")
    dim('Team',"IF [Side]=1 THEN 'Indians' ELSE 'Cubs' END")
    dim('Summary',"IF [Pitch result]='In Play' THEN [Outcome]+CHAR(10)+'Play Result:  '+[Play] ELSE [Play] END")
    e.add_calculated_field('Inning no','INT([Inning])',datatype='integer',role='dimension',field_type='ordinal')
    e.add_calculated_field('End mark',"IF [Pitch result]='In Play' THEN FLOAT([Side]) END")
    e.add_calculated_field('Bar length',"IF [Play]='On Base' THEN [Side]*0.79 ELSE [Side]*1.0 END")
    blue='#000077';red='#C10000';gold='#F8BD3D'
    a='AVG(Bar length)';b='AVG(End mark)';x='MIN(Pitch)'
    tips=['ATTR(Team)','ATTR(Pitcher)','ATTR(Count)','ATTR(Summary)']
    e.set_datasource_color_palette('Pitch result',{'Ball':gold,'Strike':blue,'In Play':red})
    e.set_datasource_color_palette('Play',{'Out':blue,'Run Scored':red,'On Base':red,'Ball':gold,'Strike':blue})
    e.configure_layered_chart(n,columns=[x],rows=['Frame','Inning no',a,b],panes=[
        dict(axis=a,mark_type='Bar',detail='Play ID',color='Pitch result',tooltip=tips,mark_style={'size':'0.15','has-stroke':'false'}),
        dict(axis=b,mark_type='Shape',detail='Play ID',shape='Play',tooltip=tips,mark_style={'size':'0.82'})])
    # Small original marker glyphs only, generated from vector geometry.
    def markers(directory):
        import struct,zlib
        def chunk(kind,d):
            return struct.pack('>I',len(d))+kind+d+struct.pack('>I',zlib.crc32(kind+d))
        def glyph(name):
            def pixel(a,b):
                x=abs(a-23.5);y=abs(b-23.5);d=(x*x+y*y)**.5
                if name=='Out':
                    return bytes((0,0,119,255 if x+y<24 else 0))
                if name=='On Base' and d<15.5:return b'\xff\xff\xff\xff'
                return bytes((193,0,0,255 if d<=22.5 else 0))
            data=b''.join(b'\0'+b''.join(pixel(x,y) for x in range(48)) for y in range(48))
            return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',48,48,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(data))+chunk(b'IEND',b''))
        assets={}
        for k in ['Out','On Base','Run Scored']:
            f=Path(directory)/(k+'.png')
            f.write_bytes(glyph(k))
            assets[k]=str(f)
        e.set_shape_palette('Play',assets,palette='Results')
    with TemporaryDirectory() as temp:markers(temp)
    for j in (0,1):
        e.configure_custom_tooltip(n,[dict(text='Team Pitching:\t'),dict(field=tips[0]),dict(text='\nPitcher:\t'),dict(field=tips[1],bold=True),dict(text='\nInning:\t'),dict(field='Inning no'),dict(text='\nCount:\t'),dict(field=tips[2]),dict(text='\nResult:\t'),dict(field=tips[3])],pane_index=j)
    def scale(k,sc,lo,hi):
        return {'field':k,'scope':sc,'type':'space','attr':'space','field-type':'quantitative','class':'0','range-type':'fixed','min':lo,'max':hi}
    ax=dict(encodings=[scale(x,'cols',0,52),scale(a,'rows',-1.45,1.45),dict(scale(b,'rows',-1.45,1.45),fold='true',synchronized='true')])
    e.configure_worksheet_style(n,hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_col_field_labels=True,hide_row_field_labels=True,hide_sort_controls=True,axis_style=ax,
        table_dividers=[dict(scope='rows',line_pattern='solid',stroke_color='#F2F2F2',div_level='1'),dict(scope='cols',line_visibility='off')],
        header_formats=[dict(field='Frame',attr='width',value='26'),dict(field='Inning no',attr='width',value='35')],label_formats=[dict(field='Frame',attr=k,value=v) for k,v in [('text-orientation','-90'),('font-size','10'),('font-weight','bold'),('vertical-align','center')]]+[dict(field='Inning no',attr=k,value=v) for k,v in [('text-align','center'),('font-family','Rubik'),('font-size','9')]])
    def run(s,size=9,color='#333333',bold=False):return dict(text=s,font_size=size,font_color=color,bold=bold,font_name='Rubik',font_alignment='0')
    zones=[text(' ',0,0,W,H,1),zone('text',6,15,440,42,runs=[run('World Series Game 7: ',16,bold=True),run('Pitch-by-Pitch',16)]),
       zone('text',6,52,440,36,runs=[run('Each | represents a pitch in an inning\nHome team points up, Visiting team points down')]),
       zone('text',6,84,442,32,runs=[run('| Ball    ',9,gold),run('| Strike    ',9,blue),run('| In Play       ',9,red),run('● Run scored    ',9,red),run('○ Reached Base    ',9,red),run('◆ Out',9,blue)]),
       sheet(n,2,141,436,615),
       zone('text',0,765,229,31,runs=[run('Data source: ',8,'#888888'),run('Brooks Baseball',8,'#0089BD')]),
       zone('text',311,765,139,31,runs=[run('Designed by @VizWizB',8,'#888888')])]
    dashboard(e,zones)


if __name__ == "__main__":
    build()
