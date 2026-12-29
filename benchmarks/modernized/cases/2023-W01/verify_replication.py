"""逐行核验包内数据、工作簿结构和本地 Tableau XSD。"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cwtwb
from cwtwb.validator import validate_against_schema
from lxml import etree
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
DASHBOARD = "2023_01_04_WW01_ImageRole_DynamicZoneVisibility"
OUTPUT = HERE / "outputs/replicated-workbook.twbx"


def reference_rows():
    lock = json.loads((HERE / "inputs/source-lock.json").read_text(encoding="utf-8"))
    assert lock["source_workbook_used_by_builder"] is False
    record, = lock["extracted_data"]
    source = HERE / record["file"]
    assert source.stat().st_size == record["bytes"]
    assert sha256(source.read_bytes()).hexdigest() == record["sha256"]
    with TemporaryDirectory(dir=HERE / "outputs") as log_dir:
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={"log_dir": log_dir}) as process:
            with Connection(process.endpoint, source) as conn:
                tables = conn.catalog.get_table_names("Extract")
                definitions = {table: {c.name.unescaped for c in conn.catalog.get_table_definition(table).columns}
                               for table in tables}
                stats, = (table for table, fields in definitions.items() if "Comp" in fields)
                positions, = (table for table, fields in definitions.items() if "Player Image" in fields)
                image_rows = conn.execute_list_query(f'SELECT "Player Name", "Game ID", "Player Image" FROM {positions}')
                fact_rows = conn.execute_list_query(f'SELECT "Name", "Game ID", "All Run Metres", "Passes", "Comp" FROM {stats}')
    images = {(player, game): image or "" for player, game, image in image_rows}
    assert len(images) == len(image_rows)
    matches = [(player, game, metres, passes, images.get((player, game), ""))
               for player, game, metres, passes, comp in fact_rows if comp == "Rugby League World Cup"]
    assert len({(player, game) for player, game, *_ in matches}) == len(matches)
    return set(matches), record


def verify_data(data):
    expected, lock = reference_rows()
    assert sha256(data).hexdigest() == lock["sha256"]
    with TemporaryDirectory(dir=HERE / "outputs") as log_dir:
        packed = Path(log_dir) / "packed.hyper"
        packed.write_bytes(data)
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={"log_dir": log_dir}) as process:
            with Connection(process.endpoint, packed) as conn:
                rows = [tuple(row) for row in conn.execute_list_query('''
                    SELECT s."Name", s."Game ID", s."All Run Metres", s."Passes",
                           COALESCE(p."Player Image", '')
                    FROM "Extract"."Player Stats_0E451B0328DA4189A376C173C2EBC527" s
                    LEFT JOIN "Extract"."Player Positions_306860CA769147FC8C4635D9A41791AD" p
                      ON s."Game ID" = p."Game ID" AND s."Name" = p."Player Name"
                ''')]
    assert len(rows) == len(expected) and set(rows) == expected
    assert all(not image or image.startswith("https://") for *_, image in rows)

    def state(player, game):
        detail = []
        colors = Counter()
        for name, game_id, metres, passes, image in rows:
            same_player, same_game = name == player, game_id == game
            colors[(same_player, same_game)] += 1
            if same_player:
                detail.append({"比赛": game_id, "跑动米数": metres, "传球次数": passes,
                               "有照片地址": bool(image), "选中比赛": same_game})
        return {
            "颜色计数": {key: colors[flags] for key, flags in {
                "Both": (True, True), "Player": (True, False), "Game": (False, True), "Neither": (False, False),
            }.items()},
            "球员比赛": sorted(detail, key=lambda row: row["比赛"]),
        }

    default, selected = state("", 0), state("Brandon Smith", 21)
    single = state("Jymel Coleman", 25)
    assert not default["球员比赛"] and default["颜色计数"]["Neither"] == len(rows)
    assert selected["颜色计数"] == {"Both": 1, "Player": 4, "Game": 35, "Neither": 1076}
    assert [(r["比赛"], r["跑动米数"], r["传球次数"]) for r in selected["球员比赛"]] == [
        (8, 121, 69), (16, 132, 49), (21, 70, 105), (61, 109, 73), (63, 41, 70),
    ]
    assert single["球员比赛"] == [
        {"比赛": 25, "跑动米数": 17, "传球次数": 30, "有照片地址": False, "选中比赛": True},
    ]
    metres = [row[2] for row in rows]
    passes = [row[3] for row in rows]
    return {
        "输入": lock, "包内数据哈希": sha256(data).hexdigest(), "逐行一致": True,
        "球员场次": len(rows), "球员": len({row[0] for row in rows}), "比赛": len({row[1] for row in rows}),
        "有照片地址的场次": sum(bool(row[4]) for row in rows), "无照片地址的场次": sum(not row[4] for row in rows),
        "跑动米数": {"合计": sum(metres), "最小": min(metres), "最大": max(metres), "零值场次": metres.count(0)},
        "传球次数": {"合计": sum(passes), "最小": min(passes), "最大": max(passes), "零值场次": passes.count(0)},
        "计算复核": {"空选择和清除后": default, "Brandon Smith 比赛 21": selected, "Jymel Coleman 比赛 25": single},
    }


def verify_structure(root):
    sheets = {sheet.get("name"): sheet for sheet in root.findall("worksheets/worksheet")}
    assert set(sheets) == {"Scatter", "Bar"}
    scatter, bar = sheets["Scatter"], sheets["Bar"]
    parameters = root.find('datasources/datasource[@name="Parameters"]')
    actual_defaults = {column.get("caption"): column.get("value") for column in parameters.findall("column")}
    assert actual_defaults == {"pSelectedPlayer": '""', "pSelectedGameID": "0", "pShowPlayerDetail": "false"}
    datasource, = root.xpath('datasources/datasource[@name!="Parameters"]')
    joins = datasource.xpath('.//relation[@type="join"]')
    assert len(joins) == 2
    for join in joins:
        assert join.get("join") == "left"
        assert {t.get("name"): t.get("table") for t in join.findall("relation")} == {
            "Stats": "[Extract].[Player Stats_0E451B0328DA4189A376C173C2EBC527]",
            "Positions": "[Extract].[Player Positions_306860CA769147FC8C4635D9A41791AD]",
        }
        clauses, = join.xpath('./clause/expression[@op="AND"]')
        assert len(clauses) == 2
        assert {tuple(pair.xpath('./expression/@op')) for pair in clauses if pair.get("op") == "="} == {
            ("[Stats].[Game ID]", "[Positions].[Game ID]"),
            ("[Stats].[Name]", "[Positions].[Player Name]"),
        }
    assert datasource.xpath('./connection/cols/map[@key="[Player Image]"]/@value') == [
        "[Positions].[Player Image]"
    ]
    assert datasource.xpath('./connection/cols/map[@key="[Game ID]"]/@value') == ["[Stats].[Game ID]"]
    fields = {column.get("caption"): column for column in datasource.findall("column") if column.get("caption")}
    formulas = {caption: column.find("calculation").get("formula") for caption, column in fields.items()
                if column.find("calculation") is not None}
    assert formulas["Is Selected Player"] == "[Name] = [Parameters].[Parameter 1]"
    assert formulas["Is Selected Game"] == "[Game ID] = [Parameters].[Parameter 2]"
    assert formulas["Player Detail Visible"] == "[Parameters].[Parameter 3]"
    assert formulas["Show Player Detail"] == "TRUE"
    assert formulas["Highlight All Marks"] == "'All Marks'"
    assert all(f"'{category}'" in formulas["Colour : Scatter"] for category in ("Both", "Player", "Game", "Neither"))
    assert datasource.find('column[@name="[Player Image]"]').get("semantic-role") == "[URL]"
    assert bar.find('.//datasource-dependencies/column[@name="[Player Image]"]').get("semantic-role") == "[URL]"
    assert scatter.findtext("table/rows").endswith("[sum:Passes:qk]")
    assert scatter.findtext("table/cols").endswith("[sum:All Run Metres:qk]")
    assert scatter.find("table/panes/pane/mark").get("class") == "Circle"
    assert scatter.xpath('.//encoding[@attr="size"]/@type') == ["catsize"]
    assert len(scatter.xpath('.//encodings/lod')) == 4
    detail = set(scatter.xpath('.//encodings/lod/@column'))
    tips = "".join(scatter.xpath('.//customized-tooltip//run/text()'))
    assert all(field in tips for field in ("Name", "Game ID", "All Run Metres", "Passes"))
    assert "[none:Player Image:nk]" in bar.findtext("table/rows") and "[none:Game ID:ok]" in bar.findtext("table/rows")
    assert bar.xpath('.//mark/@class') == ["Bar", "Bar"]
    filter_column = bar.find("table/view/filter")
    assert fields["Is Selected Player"].get("name")[1:-1] in filter_column.get("column")
    assert filter_column.find("groupfilter").get("member") == "true"
    assert "<[Parameters].[Parameter 1]>" in bar.xpath('layout-options/title//run/text()')
    assert set(bar.xpath('.//encodings/text/@column')) == {
        f'[{datasource.get("name")}].[sum:{measure}:qk]' for measure in ("All Run Metres", "Passes")
    }

    db = root.find(f'dashboards/dashboard[@name="{DASHBOARD}"]')
    assert db.find("size").get("minwidth") == db.find("size").get("minheight") == "800"
    zones = db.find("zones")
    bar_zone = zones.find('.//zone[@name="Bar"]')
    scatter_zone = zones.find('.//zone[@name="Scatter"]')
    assert bar_zone.get("hidden-by-user") == "true" and not scatter_zone.get("hidden-by-user")
    assert bar_zone.getparent() is scatter_zone.getparent()
    graph = root.find("datagraph/graph")
    gate, = graph.xpath('nodes/dashboard-zone-visibility-node')
    field, = graph.xpath('nodes/single-value-field-node')
    assert gate.get("zone-id") == bar_zone.get("id")
    assert gate.get("dashboard-identifier") == db.find("simple-id").get("uuid")
    assert field.get("fieldname") == f'[{datasource.get("name")}].{fields["Player Detail Visible"].get("name")}'
    assert graph.find("edges/edge").attrib == {"from": field.get("value-output-guid"), "to": gate.get("visibility-input-guid")}
    actions = root.findall("actions/edit-parameter-action")
    assert len(actions) == 3
    bindings = {}
    for action in actions:
        assert action.find("activation").get("type") == "on-select"
        assert action.find("source").get("worksheet") == "Scatter"
        refs = {param.get("name"): param.get("value") for param in action.findall("params/param")}
        assert refs["source-field"] in detail
        clear = action.find("clear-option")
        assert clear.get("type") == "assign-fixed-value"
        bindings[refs["target-parameter"]] = clear.get("value")
    assert bindings == {"[Parameters].[Parameter 1]": "s:LROOT:", "[Parameters].[Parameter 2]": "i:0",
                        "[Parameters].[Parameter 3]": "b:false"}
    highlight = root.find('actions/action/command[@command="tsc:brush"]')
    assert {param.get("name"): param.get("value") for param in highlight.findall("param")} == {
        "exclude": "Bar", "field-captions": "Highlight All Marks", "target": DASHBOARD,
    }
    return {"活动仪表板": DASHBOARD, "工作表": sorted(sheets), "参数默认值": actual_defaults,
            "点选参数动作": len(actions), "清除动作值": bindings, "照片角色": "[URL]", "明细默认隐藏": True}


def verify(wheel=None):
    with ZipFile(OUTPUT) as archive:
        assert archive.testzip() is None
        assert not any(n.endswith(".csv") for n in archive.namelist())
        filename, = [n for n in archive.namelist() if n.endswith(".hyper")]
        data = archive.read(filename)
        workbook, = (name for name in archive.namelist() if name.endswith(".twb"))
        root = etree.fromstring(archive.read(workbook), parser=etree.XMLParser(resolve_entities=False, no_network=True))
        connection, = root.xpath('datasources/datasource/connection/named-connections/named-connection/connection[@class="hyper"]')
        assert connection.get("dbname") == filename
    schema = validate_against_schema(root)
    assert schema.schema_available and not schema.errors, schema.to_text()
    result = {
        "sha256": sha256(OUTPUT.read_bytes()).hexdigest(),
        "sdk": {"channel": "source-checkout", "version": cwtwb.__version__, "import_path": cwtwb.__file__,
                "python": sys.executable, "git_sha": None, "dirty": None},
        "xsd": {"schema_available": schema.schema_available, "schema_version": schema.schema_version,
                "valid": schema.valid, "errors": schema.errors, "error_count": len(schema.errors),
                "compatibility_warnings": schema.compatibility_warnings},
        "data": verify_data(data), "workbook_structure": verify_structure(root),
        "acceptance": {"match-data": "通过，逐行比较并独立重算选择状态", "workbook-contract": "通过，核验工作簿结构",
                       "tableau-runtime": "待验证"},
    }
    if wheel:
        package = Path(cwtwb.__file__).parent.parent
        with ZipFile(wheel) as archive:
            modules = [name for name in archive.namelist() if name.startswith("cwtwb/") and name.endswith(".py")]
            assert modules and all(archive.read(name) == (package / name).read_bytes() for name in modules)
        result["sdk"].update(wheel=str(wheel), wheel_sha256=sha256(wheel.read_bytes()).hexdigest(),
                             wheel_python_modules_matched=len(modules))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.wheel), ensure_ascii=False, indent=2))
