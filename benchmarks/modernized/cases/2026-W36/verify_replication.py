"""Inspect actual native layer bindings and dynamic-text graph, without Desktop."""
# acceptance: case-functional-contract
# acceptance: desktop-load (external gate, not tested here)
from pathlib import Path
import copy
import sys
import zipfile
from lxml import etree

OUT = Path(__file__).resolve().parent / "outputs/replicated-workbook.twbx"


def load(path):
    with zipfile.ZipFile(path) as archive:
        for filename in ("Deaths by Building.hyper", "Sewergrate locations.hyper", "Pump Locations.hyper"):
            assert any(n.endswith(filename) for n in archive.namelist()), filename
        return etree.fromstring(archive.read(next(n for n in archive.namelist() if n.endswith(".twb"))))


def column(source, caption):
    matches = source.xpath("column[@caption=$c or @name=$n]", c=caption, n=f"[{caption}]")
    assert len(matches) == 1, caption
    return matches[0]


def verify_root(root):
    sources = root.xpath("./datasources/datasource[@name!='Parameters']")
    assert len(sources) == 3
    by_file = {}
    for source in sources:
        paths = source.xpath(".//connection/@dbname")
        assert len(paths) == 1
        by_file[Path(paths[0].replace("\\", "/")).name] = source
    primary = by_file["Deaths by Building.hyper"]
    sewer = by_file["Sewergrate locations.hyper"]
    pump = by_file["Pump Locations.hyper"]
    parameter = root.find("datasources/datasource[@name='Parameters']/column")
    parameter_ref = "[Parameters]." + parameter.get("name")
    assert root.xpath("./worksheets/worksheet/@name") == ["Map"]
    table = root.find("worksheets/worksheet/table")
    assert table.find("panes").get("customization-axis") == "layer"
    assert len(table.findall("panes/pane")) == 5
    assert table.findtext("rows").count("Latitude (generated)") == 1
    assert table.findtext("cols").count("Longitude (generated)") == 1
    assert root.find("document-format-change-manifest/LayersPerPaneSpecPrimaryDS") is not None
    assert not root.findall(".//join-lod-include-overrides")
    for title, source, geometry, condition, mark in (
        ("Buildings", primary, "Building Location", "=1", "Circle"),
        ("Sewers", sewer, "Sewer Location", "=3", "Circle"),
        ("Deaths", primary, "Building Location (Deaths)", "<>1", "Circle"),
        ("Pumps", pump, "Pump Location", "=4", "Shape"),
    ):
        field = column(source, geometry)
        assert field.find("calculation").get("formula") == f"IIF({parameter_ref}{condition},MAKEPOINT([Latitude],[Longitude]),NULL)"
        prefix = f"[{source.get('name')}]."
        pane = table.find(f"panes/pane[@generated-title='{title}']")
        assert pane is not None, title
        assert pane.find("mark").get("class") == mark
        assert pane.find("encodings/lod[1]").get("column") == prefix + "[clct:" + field.get("name")[1:-1] + ":nk]"
        assert pane.find("encodings/lod[2]").get("column") == prefix + "[none:ID:ok]"
        assert len(pane.findall("encodings/lod")) == 2
        assert pane.find("encodings/geometry").get("column") == pane.find("encodings/lod[1]").get("column")
        deps = table.find(f"view/datasource-dependencies[@datasource='{source.get('name')}']")
        assert deps is not None
        assert table.find(f"view/datasources/datasource[@name='{source.get('name')}']") is not None
        assert deps.find(f"column[@name='{field.get('name')}']/calculation").get("formula") == field.find("calculation").get("formula")
        for encoding in pane.findall("encodings/*"):
            ref = encoding.get("column")
            assert ref.startswith(prefix), (title, ref)
            assert deps.find(f"column-instance[@name='{ref[len(prefix):]}']") is not None, ref
        if title == "Deaths":
            for channel in ("color", "size"):
                assert pane.find(f"encodings/{channel}").get("column") == prefix + "[sum:deaths:qk]"
        if title == "Pumps":
            classification = column(pump, "Is Broad Street Pump")
            assert classification.find("calculation").get("formula") == "[name] = 'Broad St Pump'"
            assert pane.find("encodings/color").get("column") == prefix + "[none:" + classification.get("name")[1:-1] + ":nk]"
            assert pane.find("encodings/tooltip").get("column") == prefix + "[attr:name:nk]"
    assert pane.find('encodings/shape').get('column') == pane.find('encodings/color').get('column')
    assert pump.find(".//map[@to=':filled/asterisk']/bucket").text == 'true'
    assert table.find(".//encoding[@palette='red_10_0']") is not None
    assert not primary.xpath("./column[@caption='Sewer Location' or @caption='Pump Location' or @name='[1]']")
    parameter = root.find("datasources/datasource[@name='Parameters']/column")
    assert parameter.get("caption") == "pScroll"
    assert parameter.xpath("members/member/@value") == ["1", "2", "3", "4"]
    assert len(set(parameter.xpath("members/member/@alias"))) == 4
    graph = root.find("datagraph/graph")
    targets = graph.findall("nodes/dashboard-zone-visibility-node")
    assert len(targets) == 4 and len(graph.findall("edges/edge")) == 4
    dashboard = root.find("dashboards/dashboard")
    assert dashboard.find(".//zone[@type-v2='paramctrl']") is not None
    text_fragments = ("250 buildings", "1 to 15", "sewer grates", "public pumps")
    for step, fragment in enumerate(text_fragments, 1):
        field = column(primary, f"Step {step}")
        assert field.get("datatype") == "boolean"
        assert field.find("calculation").get("formula") == f"{parameter_ref}={step}"
        ref = f"[{primary.get('name')}].{field.get('name')}"
        node = graph.find(f"nodes/single-value-field-node[@fieldname='{ref}']")
        assert node is not None
        edge = graph.find(f"edges/edge[@from='{node.get('value-output-guid')}']")
        assert edge is not None
        target = graph.find(f"nodes/dashboard-zone-visibility-node[@visibility-input-guid='{edge.get('to')}']")
        assert target is not None
        zone = dashboard.find(f".//zone[@id='{target.get('zone-id')}']")
        assert zone is not None and zone.get("type-v2") == "text"
        assert fragment in "".join(zone.itertext())
        assert (zone.get("hidden-by-user") == "true") == (step != 1)


def negative_tests(path=OUT):
    root = load(path)
    mutations = {
        "wrong_pump_geometry": (".//pane[@generated-title='Pumps']/encodings/geometry", "column", "[wrong].[clct:Pump Location:nk]"),
        "wrong_pump_source": (".//pane[@generated-title='Pumps']/encodings/lod[1]", "column", "[wrong].[clct:Pump Location:nk]"),
        "wrong_sewer_detail_source": (".//pane[@generated-title='Sewers']/encodings/lod[2]", "column", "[wrong].[none:ID:ok]"),
        "deaths_not_cumulative": ("./datasources/datasource/column[@caption='Building Location (Deaths)']/calculation", "formula", "IIF([pScroll]=2,MAKEPOINT([Latitude],[Longitude]),NULL)"),
        "fake_broad_street": ("./datasources/datasource/column[@caption='Is Broad Street Pump']/calculation", "formula", "TRUE"),
        "broken_visibility_edge": ("./datagraph/graph/edges/edge", "to", "missing"),
        "wrong_step_formula": ("./datasources/datasource/column[@caption='Step 4']/calculation", "formula", "[pScroll]=3"),
        "wrong_pump_tooltip_source": (".//pane[@generated-title='Pumps']/encodings/tooltip", "column", "[wrong].[attr:name:nk]"),
    }
    results = {}
    for name, (xpath, attr, value) in mutations.items():
        changed = copy.deepcopy(root)
        parameter_name = root.find("datasources/datasource[@name='Parameters']/column").get("name")
        value = value.replace("[pScroll]", "[Parameters]." + parameter_name)
        changed.find(xpath).set(attr, value)
        try:
            verify_root(changed)
        except AssertionError:
            results[name] = "rejected"
        else:
            raise AssertionError(f"Verifier accepted mutation: {name}")
    return results


def validate_data(output_path):
    from hashlib import sha256
    import json
    from tempfile import TemporaryDirectory
    from tableauhyperapi import HyperProcess, Connection, Telemetry
    from cwtwb.validator import load_workbook_root, validate_against_schema
    result = validate_against_schema(load_workbook_root(Path(output_path)))
    assert result.schema_available and not result.errors, result.errors
    lock = json.loads((OUT.parent.parent/'inputs/source-lock.json').read_bytes())
    records = {}
    with TemporaryDirectory() as tmp, zipfile.ZipFile(output_path) as package, HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={'log_config':''}) as hp:
        for item in lock['extracted_data']:
            file = Path(item['file']).name
            part, = [n for n in package.namelist() if Path(n).name == file]
            data = package.read(part)
            assert sha256(data).hexdigest()==item['sha256']
            target = Path(tmp)/file
            target.write_bytes(data)
            with Connection(hp.endpoint,str(target)) as conn:
                rows = conn.execute_list_query('SELECT * FROM "Extract"."Extract" ORDER BY "ID"')
            assert len(rows)==len(set(row[0] for row in rows))
            assert all(51.50 < lat < 51.52 and -.15 < lon < -.13 for *fields,lat,lon in rows)
            records[file] = rows
    homes = records['Deaths by Building.hyper']
    pumps = records['Pump Locations.hyper']
    drains = records['Sewergrate locations.hyper']
    assert [len(homes),len(pumps),len(drains)] == [250,8,325]
    deaths = [d for _,d,lat,lon in homes]
    assert (min(deaths),max(deaths),sum(deaths)) == (1,15,489)
    assert [row[2:] for row in pumps if row[1]=='Broad St Pump']==[[51.51334111,-0.13666784]]
    assert all({tuple(row[-2:]) for row in table} != {tuple(row[-2:]) for row in homes} for table in [drains,pumps])
    print('independent source counts 250 buildings, 489 deaths, 325 vents, 8 pumps')


def verify(output_path=OUT):
    validate_data(output_path)
    assert len(negative_tests(output_path)) == 8
    verify_root(load(output_path))
    print("PASS: four native source-qualified layers, cumulative deaths, real pump classification and four text bindings; live interaction NOT TESTED")


if __name__ == "__main__":
    if "--negative-tests" in sys.argv:
        import json
        print(json.dumps(negative_tests(), indent=2))
    else:
        verify(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
