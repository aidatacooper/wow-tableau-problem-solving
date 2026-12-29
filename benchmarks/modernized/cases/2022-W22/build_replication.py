"""Build the four hitter rankings from the extracted statistical table."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from tableauhyperapi import Connection, HyperProcess, Telemetry
from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
METRICS = ('WAR', 'BA', 'OPS', 'HR')
DEFAULT = 'Ken Griffey Jr.'
DASH = 'Hall of Fame hitter rankings'


def materialize(csv_path):
    source = next((HERE / 'inputs').glob('*.hyper'))
    fields = ['Name', *METRICS, *(m+'Rank' for m in METRICS)]
    projections = ['"Name"', *(f'"{m}"' for m in METRICS)]
    projections.extend(f'ROW_NUMBER() OVER (ORDER BY "{m}" DESC, "Name" ASC)' for m in METRICS)
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp, Connection(hp.endpoint,source) as conn:
        rows = conn.execute_list_query('SELECT '+', '.join(projections)+' FROM "Extract"."Extract" ORDER BY "Name"')
    with csv_path.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f); w.writerow(fields); w.writerows(rows)
    return [r[0] for r in rows]


def build():
    output = HERE / 'outputs' / 'replicated-workbook.twbx'
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        csv_path = Path(tmp) / 'Hall of Fame hitters.csv'
        names = materialize(csv_path)
        e = TWBEditor('')
        e.clear_worksheets()
        e.set_csv_connection(str(csv_path))
        e.add_parameter('Player',datatype='string',default_value=DEFAULT,domain_type='list',allowed_values=names,internal_name='[Parameter 1]')
        def dim(name,expr,typ='string'):
            e.add_calculated_field(name,expr,datatype=typ,role='dimension',field_type='nominal',internal_name=f'[{name}]')
        dim('Selection', 'IF [Name] = [Parameters].[Player] THEN "Selected" ELSE "Other" END')
        dim('Always', 'TRUE','boolean'); dim('Never','FALSE','boolean')
        titles = ['Wins above replacement  ·  click a player','Batting average','On-base plus slugging','Home runs']
        for metric,title in zip(METRICS,titles):
            rank = metric+'Rank'; row = metric+' row'; keep = metric+' window'
            # The fixed three-digit index preserves numeric order in a text row header.
            dim(row, ('IF [Selection] = "Selected" THEN "Selected - " ELSE "" END + ' if metric=='WAR' else '')+ f'"#" + RIGHT("000" + STR([{rank}]), 3) + "   " + [Name]')
            order = metric+' sort'
            priority = 'IF [Selection] = "Selected" THEN 1000 ELSE 0 END' if metric=='WAR' else '0'
            e.add_calculated_field(order, f'({priority}) - [{rank}]', datatype='integer', internal_name=f'[{order}]')
            filters = []
            if metric != 'WAR':
                dim(keep, f'ABS([{rank}] - {{ FIXED : MAX(IF [Name] = [Parameters].[Player] THEN [{rank}] END) }}) <= 5', 'boolean')
                filters = [{'column':keep,'values':[True]}]
            e.add_worksheet(metric)
            e.set_field_format(metric, {'BA':'.000','OPS':'0.000','WAR':'0.0','HR':'0'}[metric])
            e.configure_chart(metric,mark_type='Bar',rows=[row],columns=[f'SUM({metric})'],label=f'SUM({metric})',detail='Name',sort_descending=f'SUM({order})',tooltip=['Name',f'SUM({metric})']+(['Always','Never'] if metric=='WAR' else []),color='Selection',color_map={'Selected':'#236D9C','Other':'#AD703A'},filters=filters)
            e.configure_worksheet_style(metric,hide_gridlines=True,hide_row_field_labels=True)
            e.set_worksheet_title(metric,title)
        def zone(m): return {'type':'worksheet','name':m,'show_title':True,'fit':'width' if m=='WAR' else 'entire'}
        layout={'type':'container','direction':'vertical','children':[
            {'type':'container','direction':'horizontal','fixed_size':50,'children':[{'type':'text','text':'Hall of Fame hitters  |  Select a WAR bar to compare ranks','font_size':18},{'type':'paramctrl','parameter':'Player','mode':'compact','fixed_size':240}]},
            {'type':'container','direction':'horizontal','children':[zone('WAR'),{'type':'container','direction':'vertical','children':[zone(m) for m in METRICS[1:]]}]},
            {'type':'text','text':'Selected player in blue  ·  Each comparison shows up to five neighbors above and below','fixed_size':30}]}
        e.add_dashboard(DASH,width=1500,height=1100,layout=layout,worksheet_names=list(METRICS))
        e.add_dashboard_action(DASH,'parameter',source_sheet='WAR',source_field='Name',target_parameter='Player',caption='Select player',clear_behavior='keep-current')
        e.add_dashboard_action(DASH,'filter',source_sheet='WAR',target_sheet='WAR',field_mappings={'Always':'Never'},caption='Clear mark highlight',clear_behavior='show-all')
        e.set_active_dashboard(DASH)
        if output.exists():
            raise FileExistsError(output)
        e.save(output)
    return output

if __name__ == '__main__': print(build())
