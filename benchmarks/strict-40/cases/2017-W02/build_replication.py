"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
from datetime import date, timedelta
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
                settings = model(hp, db, target)
        editor = connect(target)
        render(editor, settings)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 650, 650, 'Sales Report'
# Original department artwork from the linked public Google Drive folder.
ICONS = {'Furniture': ('furniture.png', 'c73694d84719b9b7232f692bf515c18274c3e4ea4c5b1eac7485cc417b9cde24'), 'Office Supplies': ('office.png', '3446dce5f42ae4c340febb94ca667816d6d0bdcfd06d25b1084f8a5c3a695e70'), 'Technology': ('tech.png', '7627dc4b59e003ef2946244dfcf90a48ca0eabfabe84dacccc4888db8a049e6c')}

def model(hp, db, target):
    monthly, totals = defaultdict(float), defaultdict(float)
    for dept, sub, day, sales, profit in db.execute_list_query('''SELECT "Product Category", "Product Sub-Category",
            "Order Date", "Sales", "Profit" FROM "Extract"."Extract"'''):
        for key in ('All',dept):
            monthly[key,date(day.year,day.month,1)] += sales
            totals[key,sub,'Sales'] += sales
            totals[key,sub,'Profit'] += profit
    last = max(month for _,month in monthly)
    records = []
    for dept in ['All', *ICONS]:
        heading = f'Sales in {last:%B %Y} were £{monthly[dept,last]:,.0f}'
        for (key, month), amount in monthly.items():
            if dept == key:
                records.append((dept,'Trend',month,amount,amount if month==last else None,heading,None,None,None,None,None,None))
        best = sorted((sub for key,sub,m in totals if key==dept and m=='Sales'),key=lambda sub: -totals[dept,sub,'Sales'])
        for sub in best[:5]:
            records.append((dept,'Rank',None,totals[dept,sub,'Sales'],None,None,sub,totals[dept,sub,'Profit'],None,None,None,None))
        if dept in ICONS:
            records.append((dept,'Icon',None,None,None,None,None,None,None,None,1,1))
    extract(hp,target,[('Department','s'),('Panel','s'),('Month','d'),('Sales','n'),('Latest','n'),('Summary','s'),
                       ('Category','s'),('Profit','n'),('Stroke','s'),('Step','s'),('X','i'),('Y','i')],records)


def render(e, settings):
    e.add_parameter('Select department',datatype='string',default_value='All',domain_type='list',allowed_values=['All',*ICONS])
    e.add_calculated_field('Visible panel','IF [Department]=[Parameters].[Select department] THEN [Panel] ELSE "Hidden" END',datatype='string',role='dimension')
    e.add_calculated_field('Report title','IF [Department]="All" THEN "All Departments Sales Report" ELSE [Department]+" Sales Report" END',datatype='string',role='dimension')
    for metric in ['Sales','Profit','Latest']:
        e.set_field_format(metric,'c£#,##0')
    e.set_field_format('Month','*mmmm yyyy')
    def showing(panel):
        return [dict(column='Visible panel',values=[panel])]
    for title, size in [('Report title',18),('Summary',13)]:
        e.add_worksheet(title)
        e.configure_chart(title,mark_type='Text',label=title,filters=showing('Trend'))
        e.configure_worksheet_style(title,disable_tooltip=True,pane_cell_style={'font-size':str(size),'text-align':'center' if size==18 else 'left'})
    logo = 'Department logo'
    e.add_worksheet(logo)
    artwork={}
    for key,(file,digest) in ICONS.items():
        path=ROOT/'inputs'/file
        assert sha256(path.read_bytes()).hexdigest()==digest
        artwork[key]=str(path)
    e.set_shape_palette('Department',artwork,palette='SalesIcons')
    e.configure_layered_chart(logo,columns=[],rows=[],filters=showing('Icon'),panes=[
        dict(mark_type='Shape',shape='Department',shape_map={key:'SalesIcons/'+file for key,(file,_) in ICONS.items()},mark_style={'size':'1.85'})])
    e.configure_worksheet_style(logo,hide_axes=True,hide_gridlines=True,hide_table_dividers=True,hide_zeroline=True,disable_tooltip=True)
    trend = 'Sales over time'
    e.add_calculated_field('Sales month','DATENAME("month",[Month])+" "+STR(YEAR([Month]))',datatype='string',role='dimension')
    e.add_worksheet(trend)
    e.configure_layered_chart(trend,columns=['EXACTDATE(Month)'],rows=['SUM(Sales)','SUM(Latest)'],filters=showing('Trend'),panes=[
        dict(axis='SUM(Sales)',mark_type='Line',tooltip=['Sales month'],mark_style={'mark-color':'#161616','size':'0.58'}),
        dict(axis='SUM(Latest)',mark_type='Circle',tooltip=['Sales month'],label='SUM(Latest)',mark_style={'mark-color':'#161616','size':'0.35'})])
    e.configure_worksheet_style(trend,hide_axes=True,hide_table_dividers=True,panes_style=[{},dict(datalabel_style={'text-align':'center','vertical-align':'top','font-size':'9'})])
    for i,metric in enumerate(['Sales','Latest']):
        e.configure_custom_tooltip(trend,[dict(text='In '),dict(field='Sales month',bold=True),dict(text=' sales were £'),dict(field=f'SUM({metric})',bold=True)],pane_index=i)
    bars = 'Categories'
    e.add_worksheet(bars)
    e.configure_chart(bars,mark_type='Bar',rows=['Category'],columns=['SUM(Sales)'],color='SUM(Profit)',filters=showing('Rank'),sort_descending='SUM(Sales)',sort_field='Category')
    e.configure_worksheet_style(bars,hide_row_field_labels=True,hide_table_dividers=True,
        header_formats=[dict(field='Category',attr='width',value='245')],color_style={'field':'SUM(Profit)','palette':'gray_10_0'},
        pane_mark_style={'has-stroke':'true','stroke-color':'#4e555a'})
    e.configure_custom_tooltip(bars,[dict(field='Category',bold=True),dict(text=' has £'),dict(field='SUM(Sales)'),dict(text=' total sales and £'),dict(field='SUM(Profit)'),dict(text=' profit.')])
    dashboard(e,[sheet('Report title',6,9,638,65),zone('paramctrl',7,78,214,67,parameter='Select department',mode='compact'),
        sheet(logo,283,80,85,85),sheet('Summary',8,175,634,45),sheet(trend,8,222,623,159),
        text('Best selling categories',11,389,374,37,13),zone('color',425,383,218,59,worksheet=bars,field='SUM(Profit)'),sheet(bars,7,443,635,201)])


if __name__ == "__main__":
    build()
