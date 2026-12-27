"""Build the dashboard from its locked Hyper input, without a reference workbook."""
from collections import defaultdict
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
                colors = model(hp, db, target)
        editor = connect(target)
        render(editor, colors)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor('')
    e.set_hyper_connection(str(target))
    return e


NAME = 'Order frequency'
DASH = 'Orders by pair'


def model(hp, db, target):
    # Collapse repeated product lines on the left of each ordered pair.
    query = '''WITH products AS (
        SELECT "Sub-Category" a, "Sub-Category1" b, "Order ID" oid, "Product ID", MAX("Sales") amount
        FROM "Extract"."Extract" GROUP BY 1,2,3,4)
        SELECT a,b,COUNT(DISTINCT oid),SUM(amount)/COUNT(DISTINCT oid) FROM products GROUP BY a,b'''
    pairs = {(a,b):(n,float(avg)) for a,b,n,avg in db.execute_list_query(query)}
    cats = sorted({a for a,b in pairs}, key=lambda a:-pairs[a,a][0])
    titles = {cat:f'{rank:02}  {cat.upper()}' for rank,cat in enumerate(cats,1)}
    best = {a:max(pairs[a,b][1] for b in cats) for a in cats}
    peak = max(n for (a,b),(n,_) in pairs.items() if a != b)
    cells = []
    for (a,b),(orders,left) in pairs.items():
        right = pairs[b,a][1]
        high_a, high_b = left == best[a], right == best[b]
        label = f'{orders:,}' if a == b else ('●' if high_a and high_b else '')
        color = '#ffffff' if a == b else '#' + ''.join(f'{round(217+(v-217)*orders/peak):02x}' for v in (177,100,189))
        note = '   • highest average sales per order'
        lines = [f'{a}:  ${cents(left):,.2f}' + (note if high_a else '')]
        if a != b:
            lines.append(f'{b}:  ${cents(right):,.2f}' + (note if high_b else ''))
        cells.append((titles[a], titles[b], orders, left, right, label, color,
                      a if a == b else a+' & '+b, '\n'.join(lines)))
    extract(hp, target, [('Across','s'),('Down','s'),('Orders','i'),('First average','n'),('Second average','n'),
                         ('Indicator','s'),('Intensity','s'),('Basket','s'),('Spending','s')], cells)
    return {r[6]:r[6] for r in cells}


def render(e, colors):
    e.set_field_format('Orders','n#,##0')
    e.add_worksheet(NAME)
    e.configure_chart(NAME, mark_type='Square', columns=['Across'], rows=['Down'], label='Indicator',
        color='Intensity', color_map=colors, tooltip=['SUM(Orders)','Basket','Spending'])
    # 0.28 aggregates tooltip dimensions as ATTR, but bare custom runs use NONE.
    e.configure_custom_tooltip(NAME, [
        dict(field='SUM(Orders)',bold=True),dict(text=' unique orders included '),dict(field='ATTR(Basket)',bold=True),dict(text='\n'),
        dict(text='Average sales per order', bold=True), dict(text='\n'),
        dict(field='ATTR(Spending)')])
    e.configure_worksheet_style(NAME, hide_row_field_labels=True, hide_col_field_labels=True,
        header_formats=[dict(field='Across',attr='text-orientation',value='-90'),dict(field='Down',width='142'),dict(height_header=116)],
        pane_mark_style={'size':'2.36','mark-labels-show':'true','has-stroke':'true','stroke-color':'#ffffff'})
    e.add_dashboard(DASH, 1000, 900, layout=dict(type='container',direction='vertical',children=[
        dict(type='text',text='  WHICH SUB-CATEGORIES ARE OFTEN ORDERED TOGETHER?',fixed_size=42,font_size=16,font_color='#333333',style={'background-color':'#ECECEC'}),
        dict(type='text',text='   DARKER PURPLE INDICATES MORE ORDERS    |    ●  HIGHEST AVERAGE SALES FOR BOTH SUB-CATEGORIES',fixed_size=32,font_size=10,font_color='#83458e',style={'background-color':'#ECECEC'}),
        dict(type='worksheet',name=NAME,show_title=False,fit='entire'),
        dict(type='text',text='   #WORKOUTWEDNESDAY WEEK 14 2018     |     DESIGN BY @ANNUJACKSON',font_size=9,font_color='#777777',fixed_size=34)]))
    e.set_active_dashboard(DASH)


def cents(value):
    from decimal import Decimal, ROUND_HALF_UP
    return Decimal(str(round(value, 10))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


if __name__ == "__main__":
    build()
