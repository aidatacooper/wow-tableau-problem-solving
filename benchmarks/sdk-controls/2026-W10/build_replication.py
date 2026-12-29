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


DASHBOARD = 'Baseline YoY Revenue'
VIEWS = [('revenue-line','Line Chart','Revenue Trend'),('revenue-grid','Xtab','Revenue Crosstab'),('revenue-kpi','BAN','Current Revenue')]


def model(path):
    with hyper() as process, Connection(process.endpoint,path) as conn:
        rows=conn.execute_list_query('SELECT "Month_End", "Year", "Version", "Region", "Account", "MTD_Value", "YTD_Value" FROM "Extract"."Extract"')
    year=max(row[1] for row in rows if row[2]=='Actual' and row[5] is not None)
    latest=max(row[0].month for row in rows if row[1]==year and row[2]=='Actual' and row[5] is not None)
    base={(date.month,yr,ver,region,account):(mtd,ytd) for date,yr,ver,region,account,mtd,ytd in rows}
    model_rows=[]
    for date,yr,ver,region,account,mtd,ytd in rows:
        if not (ver=='Actual' or (ver=='Budget' and yr==year)): continue
        month=date.month
        budget=base.get((month,year,'Budget',region,account),(None,None))
        prior=base.get((month,year-1,'Actual',region,account),(None,None))
        model_rows.append((month,yr,ver,region,account,mtd,ytd,*budget,*prior, yr==year and ver=='Actual' and month==latest,
                           'Budget' if ver=='Budget' else str(yr)))
    return [('Month','int'),('Year','int'),('Version','text'),('Region','text'),('Account','text'),('MTD','real'),('YTD','real'),
            ('Budget MTD','real'),('Budget YTD','real'),('Prior MTD','real'),('Prior YTD','real'),('Current KPI','bool'),('Series','text')],model_rows


def author(e):
    for i,(name,default,values) in enumerate([('Period','YTD',['YTD','MTD']),('Baseline','No Baseline',['No Baseline','Budget','Prior Year']),
            ('Region Choice','Superstore',['Superstore','Central','East','South','West']),
            ('Revenue Type','Total Revenue',['Total Revenue','Contract Revenue','Service Revenue'])],1):
        e.add_parameter(name,'string',default,domain_type='list',allowed_values=values,internal_name=f'[Parameter {i}]')
    calc(e,'Included','[Region]=[Parameters].[Parameter 3] AND [Account]=[Parameters].[Parameter 4]','boolean','nominal')
    for name,left,right in [('Revenue','MTD','YTD'),('Budget Revenue','Budget MTD','Budget YTD'),('Prior Revenue','Prior MTD','Prior YTD')]:
        calc(e,name,f'IF [Parameters].[Parameter 1]="MTD" THEN [{left}] ELSE [{right}] END')
        e.set_field_format(name,'c"$"#,##0;-"$"#,##0')
    calc(e,'Relative Revenue','CASE [Parameters].[Parameter 2] WHEN "Budget" THEN [Revenue]-[Budget Revenue] WHEN "Prior Year" THEN [Revenue]-[Prior Revenue] ELSE [Revenue] END')
    calc(e,'Actual Line','IF [Version]="Actual" THEN [Relative Revenue] END')
    calc(e,'Budget Line','IF [Version]="Budget" THEN [Relative Revenue] END')
    calc(e,'Month Name','RIGHT("0"+STR([Month]),2)+" "+LEFT(DATENAME("month", MAKEDATE(2000,[Month],1)),3)','string','nominal')
    calc(e,'End Label','IF [Month]={ FIXED [Series],[Region],[Account] : MAX(IF NOT ISNULL([Revenue]) THEN [Month] END) } THEN [Series] END','string','nominal')
    calc(e, 'Revenue Millions', '[Revenue] / 1000000')
    e.set_field_format('Revenue Millions', 'n0.0"M"')
    for name,target in [('vs Budget','Budget Revenue'),('vs Prior','Prior Revenue')]:
        calc(e,name,f'[Revenue]-[{target}]')
        e.set_field_format(name,'n"▲ $"#,##0;"▼ $"#,##0')
    calc(e, 'Series Order', 'IF [Series]="Budget" THEN 9999 ELSE [Year] END')
    palette = {'Budget': '#000000', '2024': '#2486ff', '2025': '#006edb', '2026': '#1717ff'}
    e.set_datasource_color_palette('Series',palette)
    filters=[{'column':'Included','values':[True]}]
    trend='Revenue Trend'; actual='MIN(Actual Line)';budget='MIN(Budget Line)'
    e.add_worksheet(trend)
    e.configure_layered_chart(trend,columns=['Month Name'],rows=[actual,budget],panes=[
        {'axis':actual,'mark_type':'Line','color':'Series','label':'ATTR(End Label)','tooltip':['MIN(Revenue)','MIN(Relative Revenue)'],'mark_style':{'mark-labels-show':'true'}},
        {'axis':budget,'mark_type':'Line','color':'Series','label':'ATTR(End Label)',
         'tooltip':['MIN(Revenue)','MIN(Relative Revenue)'],
         'mark_style':{'mark-line-pattern':'dashed','mark-labels-show':'true'}}],filters=filters)
    e.configure_worksheet_style(trend, hide_col_field_labels=True, axis_style={
        'per_field':[{'field':budget, 'scope':'rows', 'attr':'display', 'value':'false'}]})
    grid='Revenue Crosstab'; e.add_worksheet(grid)
    e.configure_chart(grid,mark_type='Text',columns=['Month Name'],rows=['Series'],color='Series',
                      label='MIN(Revenue Millions)', tooltip=['MIN(Revenue)'], filters=filters,
                      sort_descending='MIN(Series Order)', sort_field='Series')
    e.configure_worksheet_style(grid, hide_col_field_labels=True, hide_row_field_labels=True)
    kpi='Current Revenue';e.add_worksheet(kpi)
    kpi_fields = ['Revenue', 'Budget Revenue', 'Prior Revenue', 'vs Budget', 'vs Prior']
    for field in kpi_fields:
        compact = f'{field} KPI Millions'
        calc(e, compact, f'[{field}] / 1000000')
        number_format = 'n"▲ $"0.0"M";"▼ $"0.0"M"' if field.startswith('vs ') else 'n"$"0.0"M"'
        e.set_field_format(compact, number_format)
    actual_kpi, budget_kpi, prior_kpi, vs_budget_kpi, vs_prior_kpi = [
        f'MIN({field} KPI Millions)' for field in kpi_fields]
    calc(e, 'KPI Period', 'STR([Year])+" "+[Parameters].[Parameter 1]', 'string', 'nominal')
    e.configure_chart(kpi, mark_type='Text', label=actual_kpi,
                      label_extra=[budget_kpi, prior_kpi, vs_budget_kpi, vs_prior_kpi,
                                   'ATTR(Account)', 'ATTR(KPI Period)'],
                      tooltip=[f'MIN({field})' for field in kpi_fields],
                      filters=filters + [{'column': 'Current KPI', 'values': [True]}])
    e.configure_custom_label(kpi, [
        {'field': 'ATTR(Account)', 'fontsize': 16, 'bold': True},
        {'text': '\n'},
        {'field': actual_kpi, 'fontsize': 21, 'bold': True, 'fontcolor': palette['2026']},
        {'text': '\n'},
        {'field': 'ATTR(KPI Period)', 'bold': True, 'fontcolor': palette['2026']},
        {'text': '\n'}, {'text': '\n'},
        {'field': vs_budget_kpi, 'fontsize': 15, 'bold': True},
        {'text': '\nVs. Budget\n('}, {'field': budget_kpi}, {'text': ')\n\n'},
        {'field': vs_prior_kpi, 'fontsize': 15, 'bold': True, 'fontcolor': palette['2025']},
        {'text': '\nVs. Prior Year\n('}, {'field': prior_kpi}, {'text': ')'},
    ])
    e.configure_worksheet_style(trend, animation_duration=2)
    for name in (grid, kpi):
        e.configure_worksheet_style(name, animation_enabled=False)
    monthly_views = {'type':'container', 'direction':'vertical', 'children':[sheet(trend), sheet(grid,fixed_size=165)]}
    baseline_help = {
        'type': 'text', 'font_size': 11, 'weight': 3,
        'text': 'Budget sets the current-year budget to zero. Prior Year sets last year to zero. '
                'The other lines show the difference from the selected baseline.',
    }
    dashboard(e, DASHBOARD, 1200, 800, [trend, grid, kpi], [
        dict(title('#WOW2026 Week 10 | Baseline YoY Revenue'), fixed_size=45),
        dict(horizontal(*[control(k) for k in ('Period', 'Revenue Type', 'Region Choice')]), fixed_size=55),
        dict(horizontal(dict(control('Baseline'), weight=1), baseline_help), fixed_size=46),
        horizontal(sheet(kpi, fixed_size=235), monthly_views),
    ])
    save(e,DASHBOARD)


if __name__ == '__main__':
    main(author,model)
