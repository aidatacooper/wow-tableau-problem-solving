"""Independent Tableau workbook. Only the pinned input extracts participate in the build."""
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


W, H, DASH = 1000, 800, 'Orders analysis'
INPUT = 0
REQUIRED_PARAMS = ['Select a Region','Frequency']

def prepare(hp, db, target):
    from collections import defaultdict
    regions = ['All'] + sorted(v for v, in sql(db,'select distinct "Region" from @'))
    rows = []
    for region in regions:
        # Customer names and order IDs are the keys supplied by this extract.
        clause = '' if region == 'All' else " WHERE \"Region\" = '" + region.replace("'","''") + "'"
        hist = sql(db,'''SELECT n,count(*) FROM (
                SELECT "Customer Name",COUNT(DISTINCT "Order ID") AS n
                FROM @ '''+clause+' GROUP BY 1) g GROUP BY 1 ORDER BY 1')
        top = sql(db,'''SELECT "Product Name", COUNT(DISTINCT "Order ID") AS n
                    FROM @ '''+clause+' GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 10')
        leaders = sum(c for n,c in hist if n >= 10)
        loc = '' if region=='All' else 'in the '+region.lower()+' region'
        title = (loc.capitalize()+' ' if loc else '') + f'{leaders} customers made 10+ orders'
        title2 = ('Top 10 products bought by customers '+loc).strip()
        for n,customers in hist:
            rows.append((region,'Customers',f'{n:02}',customers,'10+' if n>=10 else 'Under 10',
                         f'{customers} customers made {n} '+('order' if n==1 else 'orders')+' '+loc,
                         None,None,None,title,title2))
        for rank,(product,orders) in enumerate(top,1):
            rows.append((region,'Products',None,None,None,None,f'{rank:02}   {product}',orders,
                         product,title,title2))
        base=sql(db,'select "Customer Name","Product Name","Order ID" from @ '+clause)
        by_person=defaultdict(set)
        for person,product,oid in base:by_person[person].add(oid)
        buckets=defaultdict(lambda:defaultdict(set))
        for person,product,oid in base:buckets[len(by_person[person])][product].add(oid)
        for n,products in buckets.items():
            ordered=sorted(products,key=lambda x:(-len(products[x]),x))[:10]
            for rank,product in enumerate(ordered,1):
                rows.append((region,f'{n:02}',None,None,None,None,f'{rank:02}   {product}',len(products[product]),product,title,title2))
    write_model(hp,target,'Area:t|Chart:t|Orders per customer:t|Customers:i|Order group:t|Explanation:t|'
                'Product rank:t|Distinct orders:i|Product:t|Frequency headline:t|Product headline:t',rows)
    return regions,sorted({row[2] for row in rows if row[2]})


def render(e, regions):
    regions,choices=regions
    choose(e,'Frequency',['All']+choices)
    choose(e,'Select a Region',regions,'Central')
    selected = keep(e,'In region','[Area] = [Parameters].[Select a Region]')
    hist = selected+[dict(column='Chart',values=['Customers'])]
    top = selected+keep(e,'Frequency filter',"""[Chart]=IF [Parameters].[Frequency]='All' THEN 'Products' ELSE [Parameters].[Frequency] END""")
    dimension(e,'Rank caption',"""[Product headline]+IF [Parameters].[Frequency]='All' THEN '' ELSE ' | '+[Parameters].[Frequency]+' orders' END""")
    heading(e,'Customer headline','Frequency headline',hist,12)
    heading(e,'Products headline','Rank caption',top,15)
    a,b='Orders by customer','Top products'
    e.add_worksheet(a)
    e.configure_chart(a,mark_type='Bar',columns=['Orders per customer'],rows=['SUM(Customers)'],
                      color='Order group',color_map={'10+':'#4E79A7','Under 10':'#B9B0AC'},
                      tooltip=['ATTR(Explanation)'],filters=hist)
    e.configure_custom_tooltip(a,[dict(field='ATTR(Explanation)',bold=True)])
    clean(e,a,pane_mark_style={'size':'0.96'})
    e.add_worksheet(b)
    e.configure_chart(b,mark_type='Bar',rows=['Product rank'],columns=['SUM(Distinct orders)'],
                      tooltip=['ATTR(Product)','ATTR(Area)'],filters=top)
    clean(e,b,header_formats=[dict(field='Product rank',attr='width',value='258')],
          pane_mark_style={'mark-color':'#4E79A7','size':'0.95'})
    e.configure_custom_tooltip(b,[dict(field='ATTR(Product)',bold=True),
                                dict(text='  /  Region: '),dict(field='ATTR(Area)'),dict(text='\nDistinct orders: '),dict(field='SUM(Distinct orders)')])
    assemble(e,[text('Orders Analysis',10,3,460,41,19),control('Frequency',665,20,132,64),control('Select a Region',808,20,177,64),
                view('Customer headline',9,45,648,50),view(a,12,96,976,310),
                view('Products headline',9,414,975,43),view(b,12,461,976,325)])
    e.add_dashboard_action(DASH,'parameter',source_sheet=a,source_field='Orders per customer',target_parameter='Frequency',event_type='on-select',clear_behavior='set-value',clear_value='s:LROOT:All',caption='Filter products by frequency')


if __name__ == '__main__':
    build()
