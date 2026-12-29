"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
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
                survey = model(hp, db, target)
        editor = connect(target)
        render(editor, survey)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


from math import cos, sin, pi, hypot

W, H, DASH = 600, 700, 'Looks vs Personality'
INK = {'Grid':'#d6d7d8','Axis':'#555555','Dot':'#42a0a3','Inside':'#ffffff','Link':'#202020'}


def model(hp, db, target):
    sql = '''SELECT "Nationality", MAX(CASE WHEN "Gender"='Men' THEN "Value" END),
        MAX(CASE WHEN "Gender"='Women' THEN "Value" END) FROM "Extract"."Extract"
        WHERE "Measure" LIKE '%personality higher%' GROUP BY 1 ORDER BY 3 DESC,1'''
    survey = db.execute_list_query(sql)
    records = []
    for index, (nation, men, women) in enumerate(survey):
        # Local chart units are pixels on the 460 x 500 plotting surface.
        y = 487.5 - 25*index
        def polygon(key, color, points):
            for n, (x, height) in enumerate(points):
                background = color in ('Grid','Axis')
                records.append((nation,men,women,nation+' '+key,color,f'{n:03}',x,
                                height if background else None,None if background else height,
                                f'Men: {men}%' if key=='Men' else f'Women: {women}%' if key in ('Core','Women') else f'Men: {men}%   Women: {women}%'))

        def box(key, color, left, bottom, right, top):
            polygon(key,color,[(left,bottom),(right,bottom),(right,top),(left,top)])

        def circle(key, color, x, radius):
            polygon(key,color,[(x+radius*cos(i*pi/32),y+radius*sin(i*pi/32)) for i in range(64)])

        for j in range(10):
            box('cell '+str(j),'Grid',46*j+1,y-10,46*j+45,y+10)
        for x in (1.5,458.5):
            box('edge '+str(x),'Axis',x-1.5,y-12.5,x+1.5,y+12.5)
        for j in (-1,1):
            box('mid '+str(j),'Axis',229,y+6.25*j-4.5,231,y+6.25*j+4.5)
        left, right = men*4.6, women*4.6
        circle('Men','Dot',left,9)
        # White core and annulus are disjoint so the ring survives either polygon draw order.
        circle('Core','Inside',right,6)
        angles = [i*pi/32 for i in range(65)]
        polygon('Women','Dot',[(right+r*cos(a),y+r*sin(a)) for r, arc in [(9,angles),(6,angles[::-1])] for a in arc])
        if nation in ('Egyptian','Saudi Arabian','Vietnamese'):
            box('gap','Link',left+9,y-0.85,right-9,y+0.85)
            x0,y0 = (161,85) if nation=='Vietnamese' else (202,218)
            x1,y1 = (left+right)/2,y
            length = hypot(x1-x0,y1-y0)
            u,v = (x1-x0)/length,(y1-y0)/length
            polygon('arrow','Link',[(x0-v*t+u*s,y0+u*t+v*s) for s,t in
                [(0,-0.6),(length-9,-0.6),(length-9,-4),(length,0),(length-9,4),(length-9,0.6),(0,0.6)]])
    extract(hp,target,[('Nationality','s'),('Men','i'),('Women','i'),('Part','s'),('Ink','s'),
                       ('Vertex','s'),('Position','n'),('Background','n'),('Foreground','n'),('Result','s')],records)
    return survey


def render(e, survey):
    name = 'Personality preferred'
    for gender in ('Men','Women'):
        e.set_field_format(gender,'n0')
    e.add_worksheet(name)
    layers = ['AVG(Background)','AVG(Foreground)']
    e.configure_layered_chart(name,columns=['AVG(Position)'],rows=layers,hide_axes=True,
        panes=[dict(axis=axis,mark_type='Polygon',path='Vertex',detail='Part',color='Ink',color_map=INK,
                    tooltip=['Nationality','Result']) for axis in layers])
    for i in range(2):
        e.configure_custom_tooltip(name,[dict(field='ATTR(Nationality)',bold=True),dict(text='\n'),dict(field='ATTR(Result)')],pane_index=i)
    axes = [dict(field='AVG(Position)',scope='cols',range_type='fixed',min=0,max=460,**{'class':'0'})]
    axes.extend(dict(field=axis,scope='rows',range_type='fixed',min=0,max=500,**{'class':'0'},**options)
                for axis, options in zip(layers,[{},dict(synchronized='true',fold='true')]))
    e.configure_worksheet_style(name,hide_axes=True,hide_table_dividers=True,hide_gridlines=True,hide_zeroline=True,
                                axis_style={'encodings':axes})
    results = {country:(m,w) for country,m,w in survey}
    def gap(country):
        m,w = results[country]
        return w-m
    def banner(line,x,y,w,h,sz,weight=False,bg='#f3f3f4'):
        return zone('text',x,y,w,h,runs=[dict(text=line,font_alignment='0',font_size=sz,bold=weight,font_color='#333333')],style={'background-color':bg})
    def note(line,x,y,w,h):
        return zone('text',x,y,w,h,corner_radius=13,runs=[dict(text=line,font_alignment='0',font_size=8,font_color='#303030')],style={'background-color':'#ffffff','border-style':'solid','border-width':'1','border-color':'#333333'})
    dashboard(e,[
        zone('empty',0,0,600,100,style={'background-color':'#f3f3f4'}),
        banner('Across the world women are more likely than men to value\npersonality over looks',6,0,592,54,13,True),
        banner('% of people who ranked a romantic partner having a personality they liked as more\nimportant than them being good looking',6,51,592,49,10),
        zone('text',205,101,220,35,runs=[dict(text=t,font_size=sz,font_color=c,font_alignment='1') for t,sz,c in [('● ',14,INK['Dot']),('Men       ',10,'#888888'),('○ ',14,INK['Dot']),('Women',10,'#888888')]]),
        *[text(str(value),x,136,40,25,10) for value,x in [(0,113),(50,340),(100,560)]],
        *[zone('text',6,164+25*i,99,24,runs=[dict(text=country,font_size=9,font_alignment='2',font_color='#727272')]) for i,(country,m,w) in enumerate(survey)],
        sheet(name,119,163,460,500),
        note(f'The biggest differences in opinion between men and women were in Egypt ({gap("Egyptian")} points) and Saudi Arabia ({gap("Saudi Arabian")} points).',173,396,152,87),
        note("Vietnamese men were the only group who were more likely to value a partner's looks more than their personality.",132,514,148,110),
        zone('text',7,666,254,34,runs=[dict(text=t,bold=b,font_size=sz,font_alignment='0',font_color=c) for t,b,sz,c in [('You',True,12,'#ef0107'),('Gov ',True,12,'#b4b4b4'),('| yougov.com',False,9,'#b4b4b4')]]),
        text('July 23 - August 30, 2017',414,668,185,29,9,'#999999')])
if __name__ == '__main__':
    build()
