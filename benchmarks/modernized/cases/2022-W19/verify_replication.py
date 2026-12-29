"""Independent SQL oracle plus packaged-data, sheet and layout contracts."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
from lxml import etree
import xml.etree.ElementTree as ET
import zipfile
from tableauhyperapi import Connection, HyperProcess, Telemetry

CASE = Path(__file__).resolve().parent
from cwtwb.validator import validate_against_schema

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def verify():
    actions = {}

    src = next((CASE/'inputs').glob('*.hyper'))
    out = CASE/'outputs/replicated-workbook.twbx'
    assert digest(src) == json.loads((CASE/'inputs/source-lock.json').read_text())['extracted_data'][0]['sha256']
    with zipfile.ZipFile(out) as archive:
        assert archive.testzip() is None
        assert sha256(archive.read(src.name)).digest() == sha256(src.read_bytes()).digest()
        root = ET.fromstring(archive.read(next(n for n in archive.namelist() if n.endswith('.twb'))))
        schema = validate_against_schema(etree.fromstring(archive.read(next(n for n in archive.namelist() if n.endswith('.twb')))))
        assert schema.schema_available and not schema.errors, schema
        dashboard = root.find('./dashboards/dashboard')
        identifier = dashboard.find('simple-id').get('uuid')
        controls = dashboard.findall('.//zone[@type-v2="dashboard-object"][button]')
        assert len(controls) == 3
        assert all(root.find('document-format-change-manifest/'+tag) is not None
                   for tag in ('BasicButtonObject','DashboardExportButton'))
        for zone, fmt, label, x in zip(controls, ('image','pdf','powerpoint'), ('Image','PDF','PowerPoint'), (80455,85455,90455)):
            assert tuple(int(zone.get(k)) for k in ('x','y','w','h')) == (x,5882,5000,6471)
            button = zone.find('button')
            assert button.get('action') == '' and button.get('button-click-action-metadata') == fmt
            assert button.findtext('export-button-action') == (
                f'tabdoc:abstract-dashboard-button-export-wrapper dashboard-button-export-type="{fmt}" dashboarddoc-id="{identifier}"')
            visual = button.find('button-visual-state')
            assert visual.findtext('tooltip-text') == 'Download '+label
            actions[fmt] = dict(action=button.findtext('export-button-action'), tooltip=visual.findtext('tooltip-text'), asset=visual.findtext('image-path'), icon_sha256=digest(CASE/'icons'/f'{fmt}.png'))
            assert archive.read(visual.findtext('image-path')) == (CASE/'icons'/f'{fmt}.png').read_bytes()
    # kpi-data: compute all totals from original line items. Months combine across years.
    table = '"Extract"."Extract"'
    measures = 'SUM("Sales"), COUNT(DISTINCT "Order ID"), SUM("Profit"), SUM("Profit") / SUM("Sales")'
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config':''}) as hp, Connection(hp.endpoint,src) as conn:
        count,products,sales,orders,profit,ratio = conn.execute_list_query(f'SELECT COUNT(*),COUNT(DISTINCT "Product Name"),{measures} FROM {table}')[0]
        months = conn.execute_list_query(f'SELECT EXTRACT(MONTH FROM "Order Date"),{measures} FROM {table} GROUP BY 1 ORDER BY 1')
        top = conn.execute_list_query(f'SELECT "Product Name",{measures} FROM {table} GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 3')
        zero=conn.execute_list_query(f'SELECT "Product Name",SUM("Profit")/SUM("Sales") FROM {table} GROUP BY 1 HAVING SUM("Profit")=0 ORDER BY SUM("Sales") DESC LIMIT 1')[0]
    assert zero == ['Belkin OmniView SE Rackmount Kit',0.0]
    assert (count,products,orders,round(sales,2),round(profit,2),round(100*ratio,1)) == (9994,1849,5009,2297200.86,286397.02,12.5)
    assert len(months)==12 and months[0][2]==178 and round(months[-1][3],2)==43369.19
    assert top[0][0]=='Canon imageCLASS 2200 Advanced Copier' and round(top[0][1],2)==61599.82 and top[0][2]==5
    assert round(top[2][-1]*100,1)==-8.0
    sheets={w.get('name'):w for w in root.findall('./worksheets/worksheet')}
    names = ('Sales','Orders','Profit Ratio','Profit')
    assert set(sheets) == {*names, *(name+' KPI' for name in names), 'Products'}
    formulas={c.get('caption'):c.find('calculation').get('formula').replace(' ','') for c in root.findall('./datasources/datasource/column') if c.find('calculation') is not None}
    assert formulas['Count of Orders']=='COUNTD([OrderID])' and formulas['Profit Ratio']=='SUM([Profit])/SUM([Sales])'
    for name,formula in [('Sales','SUM([Sales])'),('Orders','COUNTD([OrderID])'),('Profit Ratio','SUM([Profit])/SUM([Sales])'),('Profit','SUM([Profit])')]:
        w=sheets[name]
        assert '[mn:Order Date:ok]' in w.findtext('table/cols') and w.find('.//pane/mark').get('class')=='Bar'
        assert formulas['All '+name]=='{FIXED:'+formula+'}'
        assert any(f.get('field') == w.findtext('table/cols') and f.get('value')=='false' for f in w.findall("table/style/style-rule[@element='label']/format[@attr='display']"))
        kpi = sheets[name+' KPI']
        assert not kpi.findtext('table/rows') and not kpi.findtext('table/cols')
        assert kpi.find('.//pane/mark').get('class')=='Text'
        ref=kpi.find('.//encodings/text').get('column')
        assert ref==w.findtext('table/rows')
        runs=kpi.findall('.//customized-label/formatted-text/run')
        assert [(run.get('fontsize'),run.text.strip()) for run in runs]==[('9',name.upper()),('15','<'+ref+'>')]
    # product-table: verify row grain, sort, independent domains and palette steps.
    w=sheets['Products']; sort=w.find('.//shelf-sort-v2')
    assert 'Product Name' in w.findtext('table/rows') and 'Measure Names' in w.findtext('table/cols')
    assert sort.get('direction')=='DESC' and ':Sales:' in sort.get('measure-to-sort-by')
    assert w.find('.//encodings/color').get('separate-domains')=='true'
    assert [e.get('num-steps') for e in w.findall('.//style-rule/encoding[@attr="color"]')]==['8','2','2','8']
    pane=w.find('table/panes/pane')
    assert pane.find("style/style-rule[@element='mark']/format[@attr='mark-labels-show']").get('value') == 'true'
    assert pane.find('encodings/text').get('column') == pane.find('encodings/color').get('column')
    assert pane.find('encodings/text').get('column').endswith('.[Multiple Values]')
    canon=[f'{top[0][1]:,.0f}',f'{top[0][3]:,.0f}',str(top[0][2]),f'{top[0][4]:.1%}']
    assert canon == ['61,600','25,200','5','40.9%']
    data=root.find('datasources/datasource')
    assert all(data.find(f'column[@name="[{field}]"]').get('default-format') == 'n#,##0' for field in ('Sales','Profit'))
    deps=w.find('table/view/datasource-dependencies')
    instances={i.get('name'):i.get('column') for i in deps.findall('column-instance')}
    captions={col.get('name'):col.get('caption') or col.get('name').strip('[]') for col in deps.findall('column')}
    assert [captions[instances[b.text.strip('"').split('].')[-1]]] for b in w.findall('.//manual-sort/dictionary/bucket')] == ['Sales','Profit','Count of Orders','Profit Ratio']
    def ratio_encoding(worksheet):
        key=next(c.get('name') for c in worksheet.findall('.//datasource-dependencies/column') if c.get('caption')=='Profit Ratio')
        return next(e for e in worksheet.findall('table/style/style-rule/encoding') if key.strip('[]') in e.get('field','') and e.get('attr')=='color')
    def scale_signature(enc):
        palette=enc.find('color-palette')
        return ({k:v for k,v in enc.attrib.items() if k!='field'},palette.attrib,[c.text for c in palette.findall('color')])
    scale=scale_signature(ratio_encoding(w))
    assert list(scale)==[{'attr': 'color', 'type': 'custom-interpolated', 'num-steps': '8'}, {'custom': 'true', 'name': '', 'type': 'ordered-diverging'}, ['#9a1500', '#9f220e', '#a5301e', '#ab3f2e', '#b04f40', '#b66053', '#bc7266', '#c2857b', '#c79891', '#cdada8', '#d3c2c0', '#d9d9d9', '#d0d0d0', '#c7c7c7', '#bebebe', '#b5b5b5', '#acacac', '#a3a3a3', '#9a9a9a', '#919191', '#888888', '#7f7f7f', '#777777']]
    assert scale[1]['type']=='ordered-diverging' and scale[0]['num-steps']=='8'
    assert len(scale[2])==23 and scale[2][11]=='#d9d9d9'
    signs={k:[n,round(100*r,1)] for k,n,r in [('positive',top[0][0],top[0][-1]),('negative',top[2][0],top[2][-1]),('zero',*zero)]}
    # layout-structure: native sheet zones are visible on a fixed dashboard.
    dashboard=root.find('./dashboards/dashboard'); size=dashboard.find('size')
    assert (size.get('maxwidth'),size.get('maxheight'))==('1100','850')
    zones={n.get('name'):n for n in dashboard.findall('.//zone') if n.get('name') in sheets}
    assert set(zones)==set(sheets)
    def bounds(n):
        return [round(int(n.get(k))*scale/100000) for k,scale in [('x',1100),('y',850),('w',1100),('h',850)]]
    for i, name in enumerate(names):
        label, bars = zones[name+' KPI'], zones[name]
        assert bounds(label) == [50,130+170*i,300,75] and label.get('fixed-size')=='75'
        assert bounds(bars) == [50,205+170*i,300,85]
        card=next(z for z in dashboard.iter('zone') if label in list(z))
        assert bars in list(card) and bounds(card)[2:] == [300,160]
        assert card.find("zone-style/format[@attr='background-color']").get('value')=='#675cf3'
        for child in (label,bars):
            assert child.get('show-title')=='false' and child.find("zone-style/format[@attr='margin-left']").get('value')=='10'
    for name,xy in [('Products',(360,140))]:
        n=zones[name];assert tuple(round(int(n.get(k))*scale/100000) for k,scale in [('x',1100),('y',850)])==xy
    return dict(ratio_scale=scale, sheet_bounds_px={name:bounds(zone) for name,zone in zones.items()}, source_hyper_sha256=digest(src), schema_valid=schema.valid, schema_compatibility_warnings=schema.compatibility_warnings, schema_version=schema.schema_version, exports=actions, canon_display=canon, reference_correction='Original article image reads 61,600. Existing static review transcribed 61,603.', runtime_status='Offline structural and SQL verification', sha256=sha256(out.read_bytes()).hexdigest(),rows=count,products=products,columns=['sales','distinct_orders','profit','profit_ratio'],totals=[sales,orders,profit,ratio],months=months,top_products=top,checks=['kpi-data','product-table','layout-structure','native-export-bindings-and-assets'])

if __name__=='__main__':
    print(json.dumps(verify(),indent=2))
