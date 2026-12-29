from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor, __version__
from tableauhyperapi import Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'


def source():
    item, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = HERE / item['file']
    assert path.resolve().is_relative_to((HERE / 'inputs').resolve())
    assert path.stat().st_size == item['bytes'] and sha256(path.read_bytes()).hexdigest() == item['sha256']
    return path


def hyper():
    return HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''})


def make_model(path, fields, rows):
    aliases = {'date': SqlType.date, 'time': SqlType.time, 'real': SqlType.double, 'int': SqlType.big_int,
               'text': SqlType.text, 'bool': SqlType.bool}
    definition = TableDefinition(TableName('Extract', 'Extract'), [
        TableDefinition.Column(name, aliases[kind]()) for name, kind in fields])
    with hyper() as process, Connection(process.endpoint, path, CreateMode.CREATE_AND_REPLACE) as conn:
        conn.catalog.create_schema('Extract')
        conn.catalog.create_table(definition)
        with Inserter(conn, definition) as ins:
            ins.add_rows(rows)
            ins.execute()


def calc(editor, name, formula, datatype='real', kind='quantitative', table_calc=None):
    options = {'table_calc': table_calc} if table_calc else {}
    editor.add_calculated_field(name, formula, datatype=datatype, field_type=kind,
                                role='measure' if kind=='quantitative' else 'dimension', **options)


def dashboard(editor, name, width, height, sheets, zones):
    editor.add_dashboard(name, width=width, height=height, worksheet_names=sheets,
                         layout={'type': 'container', 'direction': 'vertical', 'children': zones})


def title(text):
    return {'type': 'text', 'text': text, 'font_size': 24, 'bold': True, 'weight': 0.12}


def sheet(name, weight=1, **options):
    return {'type': 'worksheet', 'name': name, 'fit': 'entire', 'show_title': False,
            'weight': weight, **options}


def horizontal(*children, weight=1):
    return {'type': 'container', 'direction': 'horizontal', 'children': list(children), 'weight': weight}


def control(parameter, mode='dropdown'):
    return {'type': 'paramctrl', 'parameter': parameter, 'mode': mode, 'weight': 0.10}


def start(path):
    assert __version__ == '0.29.0a4'
    editor = TWBEditor('')
    editor.set_hyper_connection(str(path))
    return editor


def save(editor, active):
    editor.set_active_dashboard(active)
    OUTPUT.parent.mkdir(exist_ok=True)
    editor.save(OUTPUT)
    print(OUTPUT)


def main(author, model=None):
    if model is None:
        author(start(source()))
        return
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT.parent) as temp:
        path = Path(temp) / 'analysis-data.hyper'
        fields, rows = model(source())
        make_model(path, fields, rows)
        author(start(path))


DASHBOARD = 'Sales Pulse'
VIEWS = [('kpi','KPI','Sales KPI'),('daily','Data','Daily Sales'),('segment','Bar','Segment Change')]
BASE = '[Parameters].[Parameter 1]'
WEEKS = '[Parameters].[Parameter 2]'
DATE = 'EXACTDATE(Order Date)'


def author(e):
    e.add_parameter('Base Date','date','#2025-09-21#',domain_type='any',internal_name='[Parameter 1]')
    e.add_parameter('Weeks for the Expected Range','integer','8',min_value='5',max_value='15',granularity='1',internal_name='[Parameter 2]')
    month = f"DATETRUNC('month',{BASE})"
    previous = f"DATEADD('month',-1,{month})"
    prior_end = f"DATEADD('month',-1,{BASE})"
    for name, formula in {
        'Current MTD': f'IF [Order Date] >= {month} AND [Order Date] <= {BASE} THEN [Sales] END',
        'Previous MTD': f'IF [Order Date] >= {previous} AND [Order Date] <= {prior_end} THEN [Sales] END',
        'MTD Change': 'ZN(SUM([Current MTD]))-ZN(SUM([Previous MTD]))',
        'MTD Change Percent': 'IF SUM([Previous MTD]) <> 0 THEN [MTD Change]/SUM([Previous MTD]) END',
    }.items():
        calc(e,name,formula)
    for name in ('Current MTD', 'Previous MTD'):
        e.set_field_format(name, 'n"$"#,##0;-"$"#,##0')
    e.set_field_format('MTD Change', '*+"$"#,##0;-"$"#,##0')
    e.set_field_format('MTD Change Percent', '*+0.0%;-0.0%;0%')
    calc(e,'Change Sign','IF [MTD Change] >= 0 THEN "Increase" ELSE "Decrease" END','string','nominal')
    calc(e,'Training Days',f"[Order Date] >= DATEADD('week',-{WEEKS},{BASE}) AND [Order Date] <= {BASE}",'boolean','nominal')
    date_address = {'ordering-type':'Field','order':[{'field':DATE,'reference':'instance'}]}
    address = {name:[date_address] for name in ('Visible Days','P25','P75')}
    calc(e,'Visible Days',f'LOOKUP(MIN([Order Date]),0) >= {month} AND LOOKUP(MIN([Order Date]),0) <= {BASE}','boolean','nominal','Columns')
    for name, level in [('P25',.25),('P75',.75)]:
        calc(e,name,f'''MODEL_QUANTILE("model=gp",{level},SUM([Sales]),ATTR([Order Date]),ATTR(STR(DATEPART('weekday',[Order Date]))))''','real','quantitative','Columns')
    calc(e,'Range Status',f'IF MIN([Order Date])={BASE} AND NOT ISNULL([P25]) AND NOT ISNULL([P75]) THEN IF SUM([Sales])<[P25] THEN "Below expected" ELSEIF SUM([Sales])>[P75] THEN "Above expected" ELSE "Within expected" END END','string','nominal','Columns')
    address['Range Status']=[date_address,*(dict(date_address,field=quantile) for quantile in ('P25','P75'))]
    for name, formula in [('Month Starts',month),('Base Date Guide',BASE),('Month Ends',f"DATEADD('day',-1,DATEADD('month',1,{month}))")]:
        calc(e,name,f'DATE({formula})','date','ordinal')
    for _,_,name in VIEWS:
        e.add_worksheet(name)
    e.configure_layered_chart('Sales KPI', panes=[{
        'mark_type': 'Shape', 'label': 'SUM(Current MTD)',
        'label_extra': ['MTD Change Percent', 'MTD Change'], 'tooltip': ['SUM(Previous MTD)'],
        'mark_style': {'mark-transparency': '0', 'has-stroke': 'false', 'mark-labels-show': 'true'},
    }])
    e.set_worksheet_rich_title('Sales KPI', [
        {'text': 'Month to Date\n', 'fontsize': 10},
        {'text': 'Superstore Sales', 'fontsize': 10, 'bold': True},
    ])
    e.configure_custom_label('Sales KPI', [
        {'field': 'SUM(Current MTD)', 'fontsize': 18, 'bold': True},
        {'text': '\n'}, {'field': 'MTD Change Percent', 'fontsize': 10},
        {'text': ' ('}, {'field': 'MTD Change', 'fontsize': 10}, {'text': ') vs. prior period'},
    ])
    e.configure_worksheet_style('Sales KPI', pane_cell_style={'text-align': 'left', 'vertical-align': 'center'})
    e.configure_layered_chart('Segment Change',columns=['MTD Change'],rows=['Segment'],axis_shelf='columns',
        panes=[{'axis':'MTD Change','mark_type':'Bar','color':'Change Sign','label':'MTD Change',
                'color_map':{'Increase':'#188677','Decrease':'#bc594b'},
                'tooltip':['SUM(Current MTD)','SUM(Previous MTD)','MTD Change Percent']}],
        sort_field='Segment',sort_descending='MTD Change',sort_mode='shelf')
    date_filter=[{'column':'Training Days','values':[True]},{'column':'Visible Days','type':'categorical','values':[True]}]
    guide_fields=['MIN(Month Starts)','MIN(Base Date Guide)','MIN(Month Ends)']
    sales='SUM(Sales)'
    e.configure_layered_chart('Daily Sales',columns=[DATE],rows=[sales,'Multiple Values'],panes=[
        {'axis':sales,'mark_type':'Line','breakdown':'off','mark_style':{'mark-color':'#164e63'},
         'label':'Range Status','tooltip':['MIN(Order Date)'],'detail_extra':['P25','P75',*guide_fields]},
        {'axis':'Multiple Values','mark_type':'Area','breakdown':'off','color':'Measure Names','measure_values':['P25','P75'],
         'tooltip':[sales,'MIN(Order Date)'], 'color_map':{'P25':'#ffffff','P75':'#c7e4e0'},
         'mark_style':{'has-stroke':'false','mark-transparency':'255','mark-labels-show':'false'}}],
        filters=date_filter,table_calc_overrides=address,table_calc_context=True)
    daily_tooltip = [{'field': 'MIN(Order Date)'}, {'text': '\n'}, {'text': 'Actual Sales:\t'}, {'field': sales}]
    for pane in (0, 1):
        e.configure_custom_tooltip('Daily Sales', daily_tooltip, pane_index=pane)
    e.configure_worksheet_style('Daily Sales',hide_gridlines=True,hide_zeroline=True,axis_style={'render-fold-reversed':'true','per_field':[
        {'field':'Multiple Values','attr':'display','value':'false','scope':'rows','class':'0'}]})
    for field in guide_fields:
        e.add_reference_line('Daily Sales',axis_field=DATE,value_field=field,scope='per-pane',formula='minimum',pane_index=0,label_type='none')
    names=['Sales KPI','Daily Sales','Segment Change']
    dashboard(e,DASHBOARD,600,800,names,[title(DASHBOARD),horizontal(control('Base Date','typein'),control('Weeks for the Expected Range','slider'),weight=.11),
              sheet(names[0], fixed_size=139, show_title=True), sheet(names[1],.36), sheet(names[2],.20)])
    save(e,DASHBOARD)


if __name__ == '__main__':
    main(author)
