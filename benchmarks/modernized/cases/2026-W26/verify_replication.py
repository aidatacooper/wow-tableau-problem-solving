"""Static integration contracts; Desktop and live gestures are external gates."""
# acceptance: store-map
# acceptance: selected-store-kpi
# acceptance: drive-time-configuration
from pathlib import Path
import copy
import sys
import zipfile
from lxml import etree

HERE = Path(__file__).resolve().parent
OUT = HERE / "outputs/replicated-workbook.twbx"


def load(path):
    with zipfile.ZipFile(path) as archive:
        for filename in ("dc-grocery-clean.hyper", "Orders (Sample - Superstore).hyper"):
            assert any(n.endswith(filename) for n in archive.namelist()), filename
        return etree.fromstring(archive.read(next(n for n in archive.namelist() if n.endswith(".twb"))))


def column(source, caption):
    matches = source.xpath("column[@caption=$c or @name=$n]", c=caption, n=f"[{caption}]")
    assert len(matches) == 1, caption
    return matches[0]


def verify_root(root):
    sources = root.findall("datasources/datasource")
    assert len(sources) == 2
    masks = next(d for d in sources if d.get("caption") == "Orders (Sample - Superstore)")
    stores = next(d for d in sources if d is not masks)
    for source, filename in ((stores, "dc-grocery-clean.hyper"), (masks, "Orders (Sample - Superstore).hyper")):
        assert any(Path(n.replace("\\", "/")).name == filename for n in source.xpath(".//connection/@dbname"))
    for name, formula in (
        ("Store Location", "MAKEPOINT([Latitude],[Longitude])"),
        ("Union Station", "MAKEPOINT(38.8977, -77.0063)"),
        ("# Selected Stores", "SUM(IIF([Selected Stores],1,0))"),
    ):
        assert column(stores, name).find("calculation").get("formula") == formula
    table = root.find("worksheets/worksheet[@name='Map']/table")
    assert table is not None
    assert table.find("panes").get("customization-axis") == "layer"
    assert len(table.findall("panes/pane")) == 5
    assert table.findtext("rows").count("Latitude (generated)") == 1
    assert table.findtext("cols").count("Longitude (generated)") == 1
    assert root.find("document-format-change-manifest/LayersPerPaneSpecPrimaryDS") is not None
    assert not root.findall(".//join-lod-include-overrides")
    for source in sources:
        name = source.get("name")
        assert table.find(f"view/datasources/datasource[@name='{name}']") is not None
        assert table.find(f"view/datasource-dependencies[@datasource='{name}']") is not None
    for title, source in (("Store Location", stores), ("Union Station", stores), ("Not DC", masks), ("DC", masks)):
        pane = table.find(f"panes/pane[@generated-title='{title}']")
        assert pane is not None, title
        prefix = f"[{source.get('name')}]."
        deps = table.find(f"view/datasource-dependencies[@datasource='{source.get('name')}']")
        for encoding in pane.findall("encodings/*"):
            ref = encoding.get("column")
            assert ref.startswith(prefix), (title, ref)
            local = ref[len(prefix):]
            if local != "[Geometry (generated)]":
                assert deps.find(f"column-instance[@name='{local}']") is not None, ref
        geometry = pane.find("encodings/geometry").get("column")
        if source is stores:
            assert geometry == prefix + "[clct:" + column(stores, title).get("name")[1:-1] + ":nk]"
        else:
            assert pane.get("inert") == "true"
            assert geometry == prefix + "[Geometry (generated)]"
            assert pane.find("mark").get("class") == "Multipolygon"
            operator = "=" if title == "DC" else "<>"
            field = column(masks, title)
            assert field.find("calculation").get("formula") == f"IF [State/Province] {operator} 'District of Columbia' THEN [State/Province] END"
            for caption, role in ((title, "[State].[Name]"), ("Country/Region", "[Country].[ISO3166_2]")):
                field = column(masks, caption)
                assert field.get("semantic-role") == role
                assert deps.find(f"column[@name='{field.get('name')}']").get("semantic-role") == role
                ref = prefix + "[none:" + field.get("name")[1:-1] + ":nk]"
                assert pane.find(f"encodings/lod[@column='{ref}']") is not None
            opacity = "0" if title == "DC" else "255"
            assert pane.find("style/style-rule/format[@attr='mark-transparency']").get("value") == opacity
    bounds = table.findall("style/style-rule[@element='axis']/encoding")
    assert len(bounds) == 2 and {a.get('scope') for a in bounds} == {'rows','cols'}
    for item in bounds:
        assert item.get('projection') == 'EPSG:3857' and item.get('range-type') == 'fixed'
        axis = 'Latitude' if item.get('scope') == 'rows' else 'Longitude'
        assert item.get('field').endswith('['+axis+' (generated)]')
    station = table.find("panes/pane[@generated-title='Union Station']")
    assert station.find("encodings/tooltip") is None  # no SUM(spatial)
    assert station.find("customized-tooltip/formatted-text/run").text == 'Union Station'
    assert station.find("style/style-rule/format[@attr='shape']").get("value")==':filled/asterisk'
    store_pane = table.find("panes/pane[@generated-title='Store Location']")
    assert store_pane.find("encodings/color").get("column") == f"[{stores.get('name')}].[io:Selected Stores:nk]"
    assert store_pane.find(f"encodings/lod[@column='[{stores.get('name')}].[none:Object ID:ok]']") is not None
    for point, count in ((store_pane, 2), (station, 1)):
        refs = point.xpath("encodings/lod/@column")
        assert len(refs) == len(set(refs)) == count
        assert point.find("encodings/geometry").get("column") in refs
    expected = [f"[{stores.get('name')}].[attr:{name}:nk]" for name in ("Storename", "Address")]
    assert store_pane.xpath("encodings/tooltip/@column") == expected
    tips = store_pane.xpath("customized-tooltip/formatted-text/run/text()")
    assert [t for t in tips if t.startswith("<")] == [f"<{r}>" for r in expected]
    assert len(table.findall("panes/pane/customized-tooltip")) == 2
    kpi = root.find("worksheets/worksheet[@name='KPI']/table")
    assert kpi.xpath(".//encodings/text[contains(@column, '[cntd:Object ID:qk]')]")
    assert len(root.findall('worksheets/worksheet'))==2
    kpi_field = column(stores, "# Selected Stores").get("name")[1:-1]
    assert kpi.xpath(".//encodings/text[@column=$ref]", ref=f"[{stores.get('name')}].[usr:{kpi_field}:qk]")
    action = root.find("actions/edit-group-action")
    assert action is not None
    assert action.find("activation").get("type") == "on-select"
    assert action.find("source").get("worksheet") == "Map"
    assert action.find("add-or-remove-marks") is None  # replace the prior area
    assert action.find("params/param[@name='selection-clear-set-option']").get("value") == "exclude-all"
    assert action.find("params/param[@name='target-group']").get("value") == f"[{stores.get('name')}].[Selected Stores]"
    viewpoints = [
        root.find("windows/window[@class='worksheet'][@name='Map']/viewpoint"),
        root.find("windows/window[@class='dashboard']/viewpoints/viewpoint[@name='Map']"),
    ]
    for viewpoint in viewpoints:
        assert viewpoint is not None
        assert len(viewpoint.findall("default-map-tool-selection[@tool='32']")) == 1
        assert len(viewpoint.findall("floating-toolbar-visibility[@value='1']")) == 1


def negative_tests(path=OUT):
    root = load(path)
    mutations = {
        "wrong_store_geometry_detail": (".//pane[@generated-title='Store Location']/encodings/lod[1]", "column", "[wrong].[clct:Location:nk]"),
        "wrong_store_tip": (".//pane[@generated-title='Store Location']/encodings/tooltip[1]", "column", "[wrong].[attr:Address:nk]"),
        "wrong_drive_time_tool": (".//window[@class='worksheet'][@name='Map']/viewpoint/default-map-tool-selection", "tool", "1"),
        "hidden_dashboard_toolbar": (".//window[@class='dashboard']/viewpoints/viewpoint[@name='Map']/floating-toolbar-visibility", "value", "0"),
        "wrong_mask_source": (".//pane[@generated-title='DC']/encodings/geometry", "column", "[wrong].[Geometry (generated)]"),
        "selectable_mask": (".//pane[@generated-title='Not DC']", "inert", "false"),
        "opaque_dc": (".//pane[@generated-title='DC']/style/style-rule/format[@attr='mark-transparency']", "value", "255"),
        "wrong_mask_geographic_role": ("./datasources/datasource/column[@caption='DC']", "semantic-role", "[City].[Name]"),
        "literal_dc": ("./datasources/datasource/column[@caption='DC']/calculation", "formula", "'District of Columbia'"),
        "wrong_set_clear": ("./actions/edit-group-action/params/param[@name='selection-clear-set-option']", "value", "keep"),
    }
    results = {}
    for name, (xpath, attr, value) in mutations.items():
        changed = copy.deepcopy(root)
        changed.find(xpath).set(attr, value)
        try:
            verify_root(changed)
        except AssertionError:
            results[name] = "rejected"
        else:
            raise AssertionError(f"Verifier accepted mutation: {name}")
    return results


def verify_data(output_path, root):
    from hashlib import sha256
    import json
    import math
    from tempfile import TemporaryDirectory
    from tableauhyperapi import HyperProcess, Connection, Telemetry
    from cwtwb.validator import validate_against_schema
    result = validate_against_schema(root)
    assert result.schema_available and not result.errors, result.to_text()
    bounds = {e.get('scope'): (float(e.get('min')),float(e.get('max')))
              for e in root.findall("worksheets/worksheet[@name='Map']/table/style/style-rule[@element='axis']/encoding")}
    def project(lat,lon):
        x = 6378137*math.radians(lon)
        y = 6378137*math.asinh(math.tan(math.radians(lat)))
        assert bounds['cols'][0] <= x <= bounds['cols'][1]
        assert bounds['rows'][0] <= y <= bounds['rows'][1]
        return x,y
    project(38.8977,-77.0063)
    lock = json.loads((HERE/'inputs/source-lock.json').read_bytes())
    with zipfile.ZipFile(output_path) as pkg, TemporaryDirectory(dir=HERE/'outputs') as tmp, HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={'log_config':''}) as hp:
        for source in lock['extracted_data']:
            fn = Path(source['file']).name
            data = pkg.read(next(n for n in pkg.namelist() if n.endswith(fn)))
            assert sha256(data).hexdigest()==source['sha256']==sha256((HERE/source['file']).read_bytes()).hexdigest()
            local = Path(tmp)/fn
            local.write_bytes(data)
            with Connection(hp.endpoint,str(local)) as db:
                rows = db.execute_list_query('SELECT * FROM "Extract"."Extract"')
                if fn.startswith('dc-grocery'):
                    assert len(rows)==len({r[0] for r in rows})==90
                    assert all(name and address for _,address,name,lat,lon in rows)
                    points = [project(lat,lon) for _,_,_,lat,lon in rows]
                    assert len(set(points))==89
                    assert max(p[0] for p in points)-min(p[0] for p in points) > 14000
                    assert max(p[1] for p in points)-min(p[1] for p in points) > 20000
                else:
                    assert len(rows)==10194 and len({r[1] for r in rows})==59
                    assert sum(r[1]=='District of Columbia' for r in rows)==10
    print("90 unique store IDs at 89 coordinates and the station verified inside EPSG:3857 bounds")

def verify(output_path=OUT):
    root=load(output_path)
    verify_root(root)
    verify_data(output_path, root)
    print("PASS: native source-qualified masks, Drive Time viewpoints and set/KPI contracts; live interaction NOT TESTED")


if __name__ == "__main__":
    if "--negative-tests" in sys.argv:
        import json
        print(json.dumps(negative_tests(), indent=2))
    else:
        verify(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
