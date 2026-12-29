"""Check packaged inputs, generated Tableau structure, and independent race math."""
from collections import defaultdict
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import json
from math import ceil, isclose
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root, validate_against_schema
from PIL import Image
from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
RECORDS = (9.58, 10.49, 9.63, 10.61)


def read_locked_rows():
    item, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    path = HERE / item['file']
    assert sha256(path.read_bytes()).hexdigest() == item['sha256']
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as process:
        with Connection(process.endpoint, path) as connection:
            rows = connection.execute_list_query('SELECT * FROM "Extract"."Extract" ORDER BY "Lane", "Marker"')
    return rows, item['sha256']


def check_math(rows):
    # locked-race-math
    assert [(event, lane, marker) for event, lane, _, _, _, _, marker, *_ in rows] == [
        ('100m', lane, marker) for lane in range(1, 7) for marker in range(51)]
    for _, lane, start, end, y1, y2, _, gender, record, seconds, athlete in rows:
        assert (start, end) == (30, 360)
        assert isclose(y1, 81.82429907 - 11.573831775 * (lane - 1), abs_tol=1e-8) and y1 == y2
        assert (gender, record, seconds, athlete) == (
            (('Male', 'Female')[(lane - 1) % 2], 'World' if lane <= 2 else 'Olympic', RECORDS[lane - 1],
             ('Usain Bolt', 'Florence Griffith-Joyner', 'Usain Bolt', 'Elaine Thompson - Herah')[lane - 1])
            if lane <= 4 else (None,) * 4
        )
    finishes = []
    for user_times, expected_slowest in (((17.5, 20), 20), ((None, None), 10.61), ((25, None), 25), ((5, 8), 10.61)):
        times = (*RECORDS, *user_times)
        slowest = max(time for time in times if time is not None)
        assert slowest == expected_slowest
        lane_finishes = []
        for time in times:
            if time is None:
                lane_finishes.append(None)
                continue
            positions = [30 + 330 * min(1, marker * slowest / (50 * time)) for marker in range(51)]
            assert positions[0] == 30 and positions[-1] == 360
            assert positions == sorted(positions)
            finish = positions.index(360)
            assert finish == ceil(50 * time / slowest)
            lane_finishes.append(finish)
        finishes.append(lane_finishes)
    assert finishes[0] == [24, 27, 25, 27, 44, 50]
    return finishes[0]


def check_track_and_control_data(rows):
    frames = defaultdict(list)
    controls = []
    for _, lane, start, end, y1, y2, marker, *_ in rows:
        frames[marker].append((lane, start, start + (end - start), (y1 + y2) / 2))
        if lane == 1 and marker in range(4):
            controls.append(marker)
    assert list(frames) == list(range(51)) and controls == [0, 1, 2, 3]
    track = frames[0]
    assert all(lanes == track for lanes in frames.values())
    assert len({y for _, _, _, y in track}) == 6
    assert all(0 < start < end < 500 and 0 < y < 288 for _, start, end, y in track)
    for lane, start, end, _ in track:
        lane_points = [start + frame * (end - start) / 50 for frame, lanes in frames.items()
                       if lanes[lane - 1][0] == lane]
        assert len(lane_points) == 51 and lane_points[0] == start and lane_points[-1] == end
        assert all(left < right for left, right in zip(lane_points, lane_points[1:]))
    return {
        'lanes': len(track), 'frames': len(frames),
        'track_points_per_lane': 51,
        'control_targets_reset_back_next_finish': {
            str(frame): [0, max(0, frame - 1), min(max(frames), frame + 1), max(frames)] for frame in frames
        },
    }


def check_workbook(hyper_sha):
    # workbook-contract
    with ZipFile(OUTPUT) as bundle:
        twb, = [name for name in bundle.namelist() if name.endswith('.twb')]
        hyper, = [name for name in bundle.namelist() if name.endswith('.hyper')]
        art, = [name for name in bundle.namelist() if name.endswith('.png')]
        assert {name for name in bundle.namelist() if not name.endswith('/')} == {twb, hyper, art}
        assert sha256(bundle.read(hyper)).hexdigest() == hyper_sha
        assert not json.loads((HERE / 'inputs/source-lock.json').read_bytes()).get('derived_data')
        asset = bundle.read(art)
        assert art == f'Image/{sha256(asset).hexdigest()}.png'
        with Image.open(BytesIO(asset)) as image:
            # Pixel hashes lock the project's earlier redraw independently of PNG compression.
            assert sha256(image.tobytes()).hexdigest() == '8b634faaa6877af1109d9857db1950ae58fd1e9ff656bdc79fbad338358a9e19'
            assert image.size == (500, 288) and image.format == 'PNG'
            for xy in ((220, 148), (250, 172)):
                red, green, blue = image.getpixel(xy)
                assert green > red + 30 and green > blue + 30
            for lane in range(6):
                y = round(288 - 81.82429907 + 11.573831775 * lane)
                red, green, blue = image.getpixel((170, y))
                assert red > green + 50 and red > blue + 50
                assert image.getpixel((65, y)) == image.getpixel((405, y)) == (106, 46, 41)
        root = ET.fromstring(bundle.read(twb))
    check_race_bindings(root, art)


def check_race_bindings(root, art):
    parameters = root.findall('./datasources/datasource[@name="Parameters"]/column')
    assert [(p.get('caption'), p.get('value')) for p in parameters] == [
        ('Runner 1 Name', '"Donna"'), ('Runner 1 Time (s)', '"17.5"'),
        ('Runner 2 Name', '"Lorna"'), ('Runner 2 Time (s)', '"20"'), ('Race Marker', '0')]
    assert all(p.get('param-domain-type') == 'any' and p.get('datatype') == 'string' for p in parameters[:4])
    assert parameters[-1].find('range').attrib == {'granularity': '1', 'max': '50', 'min': '0'}
    fields = {column.get('caption'): column for column in root.findall('./datasources/datasource/column')
              if column not in parameters and column.get('caption') and column.find('calculation') is not None}
    names = {field.get('name'): f'[{caption}]' for caption, field in fields.items()}

    def formula(caption):
        raw = fields[caption].find('calculation').get('formula')
        return re.sub(r'\[[^\]]+\]', lambda match: names.get(match[0], match[0]), raw)

    assert formula('Count Markers') == '{ FIXED : MAX([Marker]) }'
    assert formula('Distance per Marker') == '[Start to End Distance] / [Count Markers]'
    assert formula('Slowest Time') == 'MAX({ FIXED : MAX([Time]) }, MAX(ZN([Input Time 1]), ZN([Input Time 2])))'
    assert formula('Lane Time % of Slowest Time') == '[Lane Time] / [Slowest Time]'
    assert formula('X to Plot') == 'MIN([X Start] + [Marker] * [Distance per Marker per Lane], [X End])'
    assert formula('Selected Frame') == '[Marker] = [Parameters].[Parameter 5]'
    assert formula('Track Y') == '([Y  Start] + [Y End]) / 2'
    assert formula('Track X') == '[X Start] + [Marker] * [Distance per Marker]'
    assert formula('Active Runner X') == 'IF [Selected Frame] THEN [X to Plot] END'
    assert formula('Start to End Distance') == '[X End] - [X Start]'
    assert formula('Runner Label').startswith('IF [Marker] = 0 OR [Marker] = [Count Markers] THEN ')
    assert formula('Active Runner Label') == 'IF [Selected Frame] THEN [Runner Label] END'
    assert formula('Finish Time') == 'IF [Marker] = [Count Markers] THEN [Lane Time] END'
    assert formula('Active Finish Time') == 'IF [Selected Frame] THEN [Finish Time] END'
    for i, param in ((1, 2), (2, 4)):
        value = f'FLOAT(TRIM([Parameters].[Parameter {param}]))'
        assert formula(f'Input Time {i}') == f'IF {value} > 0 THEN {value} END'

    race = root.find('./worksheets/worksheet[@name="Race"]/table')
    track, runner = race.findall('./panes/pane')
    assert track.find('mark').get('class') == 'Line'
    assert not race.findall('./pages')

    def instance(caption, aggregation, kind):
        name = fields[caption].get('name').strip('[]')
        return f'[{aggregation}:{name}:{kind}]'

    def field_matches(reference, caption, aggregation='none', kind='nk'):
        return reference.endswith('.' + instance(caption, aggregation, kind))

    track_x, runner_x = track.get('x-axis-name'), runner.get('x-axis-name')
    assert field_matches(track_x, 'Track X', 'min', 'qk')
    assert field_matches(runner_x, 'Active Runner X', 'min', 'qk')
    assert race.findtext('cols') == f'({track_x} + {runner_x})'
    track_y = race.findtext('rows')
    assert field_matches(track_y, 'Track Y', 'min', 'qk')
    assert field_matches(track.find('./encodings/path').get('column'), 'Audit Marker', 'none', 'ok')
    assert field_matches(track.find('./encodings/lod').get('column'), 'Lane Label')
    assert field_matches(runner.find('./encodings/color').get('column'), 'Lane Label')
    assert not race.findall('./view/filter')
    datasource, = [node for node in root.findall('./datasources/datasource') if node.get('name') != 'Parameters']
    mapped = datasource.findall('./mapped-images/mapped-image')
    assert len(mapped) == 2
    for image_spec, field in zip(mapped, ('Track X', 'X to Plot'), strict=True):
        assert image_spec.get('expression') == 'file:' + art
        assert image_spec.get('caption') == f'{field} by Track Y'
        assert image_spec.find('mapping').attrib == {
            'x': fields[field].get('name'), 'y': fields['Track Y'].get('name'),
            'left': '0.0', 'right': '500.0', 'bottom': '0.0', 'top': '288.0',
        }
        assert image_spec.find('image-options').get('show-entire-image') == 'true'
    axes = {axis.get('field'): axis.attrib for axis in race.findall('./style/style-rule[@element="axis"]/encoding')}
    assert set(axes) == {track_x, runner_x, track_y}
    for field, scope, low, high in ((track_x, 'cols', '0', '500'), (runner_x, 'cols', '0', '500'),
                                    (track_y, 'rows', '0', '288')):
        assert tuple(axes[field][attr] for attr in ('range-type', 'scope', 'min', 'max')) == ('fixed', scope, low, high)
    assert axes[runner_x]['fold'] == axes[runner_x]['synchronized'] == 'true'
    tooltip = runner.findall('./customized-tooltip/formatted-text/run')
    assert all(any(field_matches(run.text.strip('<>'), field, agg, kind) for run in tooltip if run.text)
               for field, agg, kind in (('Lane Label', 'none', 'nk'), ('Runner', 'attr', 'nk'),
                                        ('Lane Time', 'min', 'qk'), ('Record Category', 'attr', 'nk')))
    label = runner.findall('./customized-label/formatted-text/run')
    assert field_matches(label[0].text.strip('<>'), 'Active Runner Label', 'attr')
    assert field_matches(label[-1].text.strip('<>'), 'Active Finish Time', 'min', 'qk')
    line_style = {node.get('attr'): node.get('value') for node in track.findall('./style/style-rule[@element="mark"]/format')}
    assert line_style['has-stroke'] == 'false' and line_style['size'] == '0.12'
    playback = root.find('./worksheets/worksheet[@name="Playback"]/table')
    page = playback.findtext('./pages/column')
    assert field_matches(page, 'Audit Marker', 'none', 'ok')
    assert not playback.findall('./view/filter')
    assert field_matches(playback.findtext('cols'), 'X to Plot', 'min', 'qk')
    play_pane, = playback.findall('./panes/pane')
    assert play_pane.find('./encodings/lod').get('column') == page
    play_label = play_pane.findall('./customized-label/formatted-text/run')
    assert field_matches(play_label[0].text.strip('<>'), 'Runner Label', 'attr')
    assert field_matches(play_label[-1].text.strip('<>'), 'Finish Time', 'min', 'qk')
    icon_name = 'Custom/W31 Runner.png'
    shape = root.find(f'./external/shapes/shape[@name="{icon_name}"]')
    with Image.open(BytesIO(b64decode(shape.text, validate=True))) as icon:
        assert icon.size == (48, 48) and icon.mode == 'RGBA'
        assert icon.getchannel('A').getextrema() == (0, 255)
        assert sha256(icon.tobytes()).hexdigest() == '79f5ec1a2e26169cb1bc5c9dc03b08588bffcb9f049626ce63852986894f84e1'
    palette, = datasource.findall('./style/style-rule/encoding[@attr="shape"]')
    assert palette.get('field') == instance('Lane Label', 'none', 'nk')
    assert {json.loads(m.findtext('bucket')): m.get('to') for m in palette.findall('map')} == {
        f'Lane {n}': icon_name for n in range(1, 7)
    }
    for pane in (runner, play_pane):
        assert pane.find('mark').get('class') == 'Shape'
        assert pane.find('encodings/shape').get('column') == pane.find('encodings/color').get('column')
        assert field_matches(pane.find('encodings/shape').get('column'), 'Lane Label')
        assert pane.find('./style/style-rule[@element="mark"]/format[@attr="shape"]').get('value') == icon_name
        assert pane.find('./style/style-rule[@element="cell"]/format[@attr="text-align"]').get('value') == 'right'
        assert pane.find('./style/style-rule[@element="cell"]/format[@attr="vertical-align"]').get('value') == 'center'

    controls = root.find('./worksheets/worksheet[@name="Race Controls"]/table')
    assert controls.find('./panes/pane/mark').get('class') == 'Text'
    assert formula('Control Lane') == 'STR([Lane])' and formula('Control Position') == 'STR([Marker])'
    assert all(fields[name].get('datatype') == 'string' and fields[name].get('type') == 'nominal'
               for name in ('Control Lane', 'Control Position'))
    assert formula('Control Label') == ('CASE [Marker] WHEN 0 THEN "Reset" WHEN 1 THEN "Back 1" '
                                         'WHEN 2 THEN "Next 1" WHEN 3 THEN "Finish" END')
    p = '[Parameters].[Parameter 5]'
    assert formula('Control Target') == (f'CASE [Marker] WHEN 0 THEN 0 WHEN 1 THEN MAX(0, {p} - 1) '
                                        f'WHEN 2 THEN MIN([Count Markers], {p} + 1) WHEN 3 THEN [Count Markers] END')
    assert fields['Control Target'].get('datatype') == 'integer'
    assert field_matches(controls.findtext('cols'), 'Control Position')
    assert field_matches(controls.find('./panes/pane/encodings/text').get('column'), 'Control Label')
    for caption, values in (('Control Lane', {'"1"'}), ('Control Position', {'"0"', '"1"', '"2"', '"3"'})):
        control_filter, = [node for node in controls.findall('./view/filter')
                           if field_matches(node.get('column'), caption)]
        assert {member.get('member') for member in control_filter.findall('.//groupfilter[@function="member"]')} == values
    action, = root.findall('./actions/edit-parameter-action')
    assert action.find('source').attrib == {'dashboard': '100m Race', 'type': 'sheet', 'worksheet': 'Race Controls'}
    assert action.find('activation').get('type') == 'on-select'
    assert action.find('agg-type').get('type') == 'attr'
    target, = [node.get('column') for node in controls.findall('./panes/pane/encodings/lod')
               if field_matches(node.get('column'), 'Control Target', 'min', 'qk')]
    assert {node.get('name'): node.get('value') for node in action.findall('./params/param')} == {
        'source-field': target, 'target-parameter': p
    }
    clear = root.find('./actions/action[@caption="Clear control selection"]')
    assert clear.find('source').attrib == action.find('source').attrib
    assert clear.find('activation').attrib == {'auto-clear': 'true', 'type': 'on-select'}
    assert clear.find('./command/param[@name="target"]').get('value') == 'Race Controls'
    assert clear.find('./command/param[@name="on-empty"]').get('value') == 'all'
    assert [formula(name) for name in ('Clear From', 'Clear To')] == ['TRUE', 'FALSE']
    data = root.find('./worksheets/worksheet[@name="Data"]/table')
    assert 'Measure Names' in data.findtext('cols') and data.findtext('rows').count(':ok]') == 7
    detail_metrics = ('Count Markers', 'Distance per Marker', 'Slowest Time', 'Time', 'Lane Time',
                      'Lane Time % of Slowest Time', 'Distance per Marker per Lane', 'X to Plot')
    prefix = f'[{datasource.get("name")}].'
    expected_aliases = {
        f'"{prefix}{instance(name, "min", "qk") if name != "Time" else "[min:Time:qk]"}"': name
        for name in detail_metrics
    }
    members = data.findall('./view/filter/groupfilter/groupfilter[@function="member"]')
    assert len(members) == len(detail_metrics) and {node.get('member') for node in members} == set(expected_aliases)
    aliases = datasource.findall('./column[@name="[:Measure Names]"]/aliases/alias')
    assert len(aliases) == len(detail_metrics)
    assert {alias.get('key'): alias.get('value') for alias in aliases} == expected_aliases
    assert not any(fields['Selected Frame'].get('name')[1:-1] in node.get('column', '')
                   for node in data.findall('./view/filter'))
    dashboard = root.find('./dashboards/dashboard[@name="100m Race"]')
    size = dashboard.find('size')
    assert (size.get('maxwidth'), size.get('maxheight')) == ('1000', '800')
    zones = dashboard.findall('.//zone[@type-v2="paramctrl"]')
    assert [(zone.get('param'), zone.get('mode')) for zone in zones] == [
        (f'[Parameters].[Parameter {i}]', 'type_in' if i < 5 else 'slider') for i in range(1, 6)]
    assert dashboard.find('.//zone[@name="Race"]') is not None
    assert dashboard.find('.//zone[@name="Race Controls"]') is not None
    assert root.find('./windows/window[@name="100m Race"]').get('maximized') == 'true'
    play_dashboard = root.find('./dashboards/dashboard[@name="100m Race Playback"]')
    card, = play_dashboard.findall('.//zone[@type-v2="currpage"]')
    assert card.get('name') == 'Playback' and card.get('slider') == '1'
    assert tuple(card.get(k) for k in ('x', 'y', 'w', 'h')) == ('71500', '11200', '26800', '12000')
    assert [zone.get('param') for zone in play_dashboard.findall('.//zone[@type-v2="paramctrl"]')] == [
        f'[Parameters].[Parameter {i}]' for i in range(1, 5)]
    play_window = root.find('./windows/window[@name="100m Race Playback"]')
    assert play_window.findtext('.//viewpoint[@name="Playback"]/current-page/multibucket/bucket') == '0'
    play_id = play_window.find('simple-id').get('uuid')
    assert any(play_id in button.get('action', '') for button in dashboard.findall('.//button'))
    assert not data.findall('./pages')


def verify():
    rows, hyper = read_locked_rows()
    finishes = check_math(rows)
    track_and_controls = check_track_and_control_data(rows)
    check_workbook(hyper)
    schema = validate_against_schema(load_workbook_root(OUTPUT))
    assert schema.schema_available and not schema.errors, schema.errors
    return {'sha256': sha256(OUTPUT.read_bytes()).hexdigest(), 'locked_rows': len(rows), 'finish_markers': finishes,
            'expected_detail_metric_keys': len(rows) * 8, 'mapped_background_dimensions': [500, 288],
            'track_and_controls': track_and_controls, 'tableau_xsd': 'passed',
            'acceptance': {'locked-race-math': 'passed', 'workbook-contract': 'passed', 'desktop-open': 'pending',
                           'cloud-default': 'pending', 'runner-controls': 'pending', 'marker-and-tooltips': 'pending',
                           'native-pages-and-image': 'pending'}}


if __name__ == '__main__':
    print(json.dumps(verify()))
