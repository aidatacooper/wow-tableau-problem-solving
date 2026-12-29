"""Independent Hyper oracle and generated workbook/action artifact contracts."""
from pathlib import Path
from hashlib import sha256
import json, math
from zipfile import ZipFile
from lxml import etree
from cwtwb.validator import load_workbook_root, validate_against_schema
from tableauhyperapi import HyperProcess,Telemetry,Connection
HERE=Path(__file__).resolve().parent
ACCEPTANCE_IDS=('default-state-city-sales','trellis-top25-out-partition','set-action-contract')

def oracle():
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as h:
        with Connection(h.endpoint,str(next((HERE/'inputs').glob('*.hyper')))) as c:
            table=c.catalog.get_table_names('Extract')[0]
            count=int(c.execute_scalar_query(f'SELECT COUNT(*) FROM {table}'))
            totals=c.execute_list_query(f'SELECT "State",SUM("Sales") FROM {table} GROUP BY "State" ORDER BY SUM("Sales") DESC, "State"')
            cities=c.execute_list_query(f'SELECT "State","City",SUM("Sales") FROM {table} GROUP BY "State","City" ORDER BY "State","City"')
    assert count==9994 and len(totals)==49
    assert math.isclose(sum(float(v) for _,v in totals),2297200.8603,abs_tol=1e-6)
    assert len(set(float(v) for _,v in totals))==49, 'unique rank requires deterministic no-tie data'
    ranked=[{'state':s,'sales':float(v),'global_rank':i+1} for i,(s,v) in enumerate(totals)]
    scenarios={}
    for selected,_ in totals:
        trellis=[dict(row,col=i%5,row=i//5,label_row=i//5+0.5) for i,row in enumerate(r for r in ranked if r['state']!=selected) if i<25]
        bubbles=[{'city':city,'sales':float(sales)} for state,city,sales in cities if state==selected]
        assert len(trellis)==25 and len({(r['row'],r['col']) for r in trellis})==25
        assert all(r['state']!=selected for r in trellis)
        assert math.isclose(sum(r['sales'] for r in bubbles),dict(totals)[selected],abs_tol=1e-7)
        scenarios[selected]={'trellis':trellis,'cities':bubbles,'city_count':len(bubbles)}
    assert ranked[25]['state']=='Oklahoma'
    assert scenarios['Oklahoma']['city_count']==7
    assert scenarios['California']['trellis'][-1]['state']=='Oklahoma'
    return {'input_rows':count,'state_count':49,'states':ranked,'selection_scenarios':scenarios,'browser_actions_executed':False,'cloud_csv_scope':'Exported dashboard CSV covers its first worksheet (Selected State), not the complete trellis; trellis verification uses independent Hyper oracle, artifact contracts and visible Cloud labels.'}

def artifact_contract():
    book = HERE / 'outputs/replicated-workbook.twbx'
    validation = validate_against_schema(load_workbook_root(book))
    assert validation.schema_available and not validation.errors, validation.errors
    data, = json.loads((HERE/'inputs/source-lock.json').read_bytes())['extracted_data']
    assert sha256((HERE/data['file']).read_bytes()).hexdigest() == data['sha256']
    with ZipFile(book) as z:
        assert z.testzip() is None
        package, = [name for name in z.namelist() if name.endswith('.hyper')]
        assert sha256(z.read(package)).hexdigest() == data['sha256']
        root=etree.fromstring(z.read(next(n for n in z.namelist() if n.endswith('.twb'))))
    ds=root.find('datasources/datasource')
    semantic={n.get('key'):n.get('value') for n in ds.findall('semantic-values/semantic-value')}
    assert semantic['[Country].[Name]']=='"United States"'
    assert semantic['[State].[Name]']=='%null%'
    group=ds.find("group[@caption='Selected Set']/groupfilter")
    assert group.get('function')=='member' and group.get('member')=='"Oklahoma"'
    for name in ['State','City']:
        column=next(n for n in ds.findall('column') if (n.get('caption') or n.get('name').strip('[]'))==name)
        assert column.get('semantic-role')==f'[{name}].[Name]'
    for name in ['Latitude (generated)','Longitude (generated)','Geometry (generated)']:
        assert not ds.findall(f"column[@name='[{name}]']")
    states=root.find("worksheets/worksheet[@name='States']/table")
    detail=root.find("worksheets/worksheet[@name='Selected State']/table")
    assert len(states.findall('panes/pane'))==2 and len(detail.findall('panes/pane'))==2
    assert states.find('view/mapsources/mapsource') is not None
    computed_sort=states.find('view/computed-sort')
    assert computed_sort is not None and computed_sort.get('direction')=='DESC'
    assert computed_sort.get('column').endswith('.[none:State:nk]')
    assert computed_sort.get('using').endswith('.[sum:Sales:qk]')
    fields={n.get('caption'):n.get('name') for n in ds.findall('column') if n.get('caption')}
    deps=states.find('view/datasource-dependencies')
    global_rank, = [n for n in deps.findall('column-instance') if n.get('column') == fields['Global Rank']]
    global_address, = global_rank.findall('table-calc')
    assert global_address.get('ordering-type') == 'Field'
    assert [n.get('field') for n in global_address.findall('order')] == [
        f"[{ds.get('name')}].[io:Selected Set:nk]", f"[{ds.get('name')}].[State]"]
    state = computed_sort.get('column')
    assert state == f"[{ds.get('name')}].[none:State:nk]"
    pill, = [n for n in deps.findall('column-instance') if n.get('name') == '[none:State:nk]']
    assert pill.get('column') == '[State]' and pill.get('derivation') == 'None'
    for caption in ['Cols', 'Rows', 'State Rank', 'Label Rows']:
        instance, = [n for n in deps.findall('column-instance') if n.get('column') == fields[caption]]
        entries = instance.findall('table-calc')
        expected = [None]
        if caption == 'Label Rows':
            expected.append(f"[{ds.get('name')}].{fields['Rows']}")
        assert [node.get('field') for node in entries] == expected
        for node in entries:
            # An explicit one-element order references the same view instance
            # as descending sales. Membership is a partition, never an address.
            assert node.get('ordering-type') == 'Field' and node.get('ordering-field') is None
            address, = node.findall('order')
            assert address.get('field') == state
    formulas = {node.get('caption'): node.find('calculation').get('formula')
                for node in ds.findall('column') if node.find('calculation') is not None}
    assert formulas['Cols'] == 'FLOAT(INT((INDEX()-1)%5))'
    assert formulas['Rows'] == 'FLOAT(INT((INDEX()-1)/5))'
    assert formulas['Label Rows'] == fields['Rows'] + '+0.5'
    assert formulas['State Rank'] == formulas['Global Rank'] == 'RANK_UNIQUE(SUM([Sales]))'
    assert states.find('panes/pane/encodings/geometry').get('column').endswith('.[Geometry (generated)]')
    assert len(detail.findall('panes/pane[2]/encodings/lod'))==2
    hidden=states.find("view/filter[@kind='hide']")
    assert hidden is not None
    inverse=hidden.find('groupfilter')
    assert inverse.get('function')=='except'
    assert [n.get('function') for n in inverse]==['level-members','member']
    assert inverse[1].get('member')=='true'
    assert not any(n.text.endswith('.[io:Selected Set:nk]') for n in states.findall('view/slices/column'))
    assert states.find("view/filter[@class='quantitative']/max").text=='25'
    selected=detail.find('view/filter/groupfilter')
    assert selected.get('member')=='true'
    action=root.find('actions/edit-group-action')
    assert action.find('activation').get('type')=='on-select'
    assert action.find('source').get('worksheet')=='States'
    assert action.find('single-select').get('value')=='true'
    params={n.get('name'):n.get('value') for n in action.findall('params/param')}
    assert params['add-or-remove-marks']=='assign'
    assert params['selection-clear-set-option']=='do-nothing'
    assert params['target-group'].endswith('.[Selected Set]')
    return {'generated_geography':True,'trellis_out_partition_top25':True,'initial_selection':'Oklahoma','set_action':params,'browser_event_execution':False}

def verify():
    if not __debug__:
        raise RuntimeError("Assertions are required")
    (HERE / 'evidence').mkdir(exist_ok=True)
    result={'oracle':oracle(),'artifacts':artifact_contract()}
    # Canonical complete snapshot of the archived 49-state oracle. Source
    # sales use 1/10000 units. All city values, national ranks and 1225 slots
    # participate in the same comparison, independent of floating scan order.
    snapshot = json.loads(json.dumps(result['oracle']))
    def exact_sales(row):
        value = row['sales'] * 10_000
        assert abs(value - round(value)) < 1e-4
        row['sales'] = round(value)
    for state in snapshot['states']:
        exact_sales(state)
    for scenario in snapshot['selection_scenarios'].values():
        for item in scenario['cities'] + scenario['trellis']:
            exact_sales(item)
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    assert sha256(payload.encode()).hexdigest() == '527bfbe42d3ed70df092d0008bb6d5e2f7412800744c33b5b608ed85f421d15e'
    comparison=HERE/'evidence/cloud-data-comparison.json'
    if comparison.exists() and json.loads(comparison.read_text(encoding='utf-8')).get('status')=='pass':
        from verify_cloud_data import compare
        compare(strict_workbook=False)
    (HERE/'evidence/data-contract.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('PASS: 49 independent selection scenarios, generated geography and set action contracts')
if __name__=='__main__':verify()
