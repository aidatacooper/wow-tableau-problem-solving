"""Build the race from its locked Hyper extract and a blank workbook."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from base64 import b64encode
from io import BytesIO

from PIL import Image, ImageDraw

from cwtwb import __version__
from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / 'outputs/replicated-workbook.twbx'
DASHBOARD = '100m Race'
PLAYBACK = '100m Race Playback'
CONTROLS = 'Race Controls'
PARAMETERS = (
    ('Runner 1 Name', 'Donna'), ('Runner 1 Time (s)', '17.5'),
    ('Runner 2 Name', 'Lorna'), ('Runner 2 Time (s)', '20'),
)
METRICS = ('Count Markers', 'Distance per Marker', 'Slowest Time', 'Time', 'Lane Time',
           'Lane Time % of Slowest Time', 'Distance per Marker per Lane', 'X to Plot')


# The original project drew these assets programmatically. Build both
# from the same track coordinates without reading an existing workbook.
SCALE = 4

def png(image):
    stream = BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()

def draw_stadium():
    canvas = Image.new('RGB', (500 * SCALE, 288 * SCALE), '#f9f4e9')
    draw = ImageDraw.Draw(canvas)

    def box(x0, y0, x1, y1):
        return tuple(round(value * SCALE) for value in (x0, y0, x1, y1))

    draw.rounded_rectangle(box(27, 18, 486, 271), radius=126 * SCALE, fill='#963f36', outline='#84342d', width=SCALE)
    draw.rectangle(box(13, 200.4, 360, 270), fill='#963f36')
    for stripe in range(12):
        x = 13 + stripe * 28
        draw.rectangle(box(x, 200.4, x + 10, 270), fill='#9b4339')
    for lane in range(7):
        inset = lane * 11.574
        y = 200.3888 + inset
        top = 18 + (6 - lane) * 11.574
        radius = (y - top) / 2
        draw.arc(box(27 + (6 - lane) * 11.574, top, 27 + (6 - lane) * 11.574 + 2 * radius, y),
                 90, 270, fill='#dcab95', width=SCALE)
        draw.line(box(155, top, 360, top), fill='#dcab95', width=SCALE)
        draw.arc(box(360 - radius, top, 360 + radius, y), 270, 90, fill='#efc3a7', width=SCALE)
        draw.line(box(13, y, 360, y), fill='#efc3a7', width=SCALE)
    draw.rounded_rectangle(box(105, 95, 410, 193), radius=49 * SCALE, fill='#e9d9af')
    grass_size = (293 * SCALE, 86 * SCALE)
    grass = Image.new('RGB', grass_size, '#40804a')
    grass_draw = ImageDraw.Draw(grass)
    for stripe in range(0, 293, 36):
        grass_draw.rectangle(box(stripe, 0, stripe + 17, 86), fill='#4e9052')
    mask = Image.new('L', grass_size)
    ImageDraw.Draw(mask).rounded_rectangle(box(0, 0, 293, 86), radius=43 * SCALE, fill=255)
    canvas.paste(grass, (111 * SCALE, 101 * SCALE), mask)
    for x in (30, 360):
        draw.line(box(x, 200.3888, x, 269.8328), fill='#fff0cb', width=2 * SCALE)
    for lane in range(6):
        center = 288 - 81.82429907 + 11.573831775 * lane
        for left, right in ((35, 110), (365, 459)):
            draw.rounded_rectangle(box(left, center - 4.7, right, center + 4.7), radius=2 * SCALE,
                                   fill='#6a2e29')
    return png(canvas.resize((500, 288), Image.Resampling.LANCZOS))



def draw_runner():
    icon = Image.new('RGBA', (96, 96))
    draw = ImageDraw.Draw(icon)
    limbs = [((54, 29), (46, 51), (64, 66), (79, 60)),
             ((46, 51), (32, 68), (14, 76)), ((53, 32), (67, 40), (79, 30)),
             ((53, 32), (36, 36), (28, 49))]
    for limb in limbs:
        draw.line(limb, fill='#ffffff', width=13, joint='curve')
    for limb in limbs:
        draw.line(limb, fill='#163f50', width=7, joint='curve')
    draw.ellipse((53, 9, 75, 31), fill='#163f50', outline='#ffffff', width=4)
    return png(icon.resize((48, 48), Image.Resampling.LANCZOS))


def add_art(editor):
    background = b64encode(draw_stadium()).decode("ascii")
    for x in ("Track X", "X to Plot"):
        editor.add_background_image(x, "Track Y", background, left=0, right=500, bottom=0, top=288)
    with TemporaryDirectory() as folder:
        runner = Path(folder) / "W31 Runner.png"
        runner.write_bytes(draw_runner())
        editor.set_shape_palette("Lane Label", {f"Lane {i}": str(runner) for i in range(1, 7)})


def configure_fields(editor):
    p1, t1, p2, t2, page = (f'[Parameters].[Parameter {i}]' for i in range(1, 6))
    for index, (name, default) in enumerate(PARAMETERS, 1):
        editor.add_parameter(name, 'string', default, domain_type='any', internal_name=f'[Parameter {index}]')
    editor.add_parameter('Race Marker', 'integer', '0', min_value='0', max_value='50', granularity='1',
                         internal_name='[Parameter 5]')

    def calc(name, formula, data='real', role='measure', kind='quantitative'):
        editor.add_calculated_field(name, formula, datatype=data, role=role, field_type=kind)

    def text(name, formula):
        calc(name, formula, 'string', 'dimension', 'nominal')

    calc('Count Markers', '{ FIXED : MAX([Marker]) }', 'integer')
    calc('Start to End Distance', '[X End] - [X Start]', role='dimension', kind='ordinal')
    calc('Distance per Marker', '[Start to End Distance] / [Count Markers]')
    for number, param in ((1, t1), (2, t2)):
        calc(f'Input Time {number}', f'IF FLOAT(TRIM({param})) > 0 THEN FLOAT(TRIM({param})) END')
    calc('Slowest Time', 'MAX({ FIXED : MAX([Time]) }, MAX(ZN([Input Time 1]), ZN([Input Time 2])))')
    calc('Lane Time', 'IF [Lane] = 5 THEN [Input Time 1] ELSEIF [Lane] = 6 THEN [Input Time 2] ELSE [Time] END')
    calc('Lane Time % of Slowest Time', '[Lane Time] / [Slowest Time]')
    calc('Distance per Marker per Lane', '[Distance per Marker] / [Lane Time % of Slowest Time]')
    calc('X to Plot', 'MIN([X Start] + [Marker] * [Distance per Marker per Lane], [X End])')
    calc('Selected Frame', f'[Marker] = {page}', 'boolean', 'dimension', 'nominal')
    calc('Track Y', '([Y  Start] + [Y End]) / 2')
    calc('Track X', '[X Start] + [Marker] * [Distance per Marker]')
    calc('Active Runner X', 'IF [Selected Frame] THEN [X to Plot] END')
    text('Runner', f'CASE [Lane] WHEN 5 THEN {p1} WHEN 6 THEN {p2} ELSE [Athlete] END')
    text('Record Category', 'IF [Lane] <= 4 THEN [Record] + " " + [Gender] ELSE "" END')
    text('Lane Label', '"Lane " + STR([Lane])')
    text('Runner Label', 'IF [Marker] = 0 OR [Marker] = [Count Markers] THEN '
         'IF [Lane] <= 4 THEN [Record Category] ELSE [Runner] END END')
    text('Active Runner Label', 'IF [Selected Frame] THEN [Runner Label] END')
    for field in ('Lane', 'Marker', 'X Start', 'X End', 'Y  Start', 'Y End'):
        calc(f'Audit {field}', f'[{field}]', 'integer' if field in ('Lane', 'Marker') else 'real',
             'dimension', 'ordinal')
    calc('Finish Time', 'IF [Marker] = [Count Markers] THEN [Lane Time] END')
    calc('Active Finish Time', 'IF [Selected Frame] THEN [Finish Time] END')
    text('Control Lane', 'STR([Lane])')
    text('Control Position', 'STR([Marker])')
    text('Control Label', 'CASE [Marker] WHEN 0 THEN "Reset" WHEN 1 THEN "Back 1" '
         'WHEN 2 THEN "Next 1" WHEN 3 THEN "Finish" END')
    calc('Control Target', f'CASE [Marker] WHEN 0 THEN 0 WHEN 1 THEN MAX(0, {page} - 1) '
         f'WHEN 2 THEN MIN([Count Markers], {page} + 1) WHEN 3 THEN [Count Markers] END', 'integer')
    calc('Clear From', 'TRUE', 'boolean', 'dimension', 'nominal')
    calc('Clear To', 'FALSE', 'boolean', 'dimension', 'nominal')
    editor.set_field_format('Lane Time', 'n#,##0.00"s";-#,##0.00"s"')
    editor.set_field_format('Finish Time', 'n#,##0.00"s";-#,##0.00"s"')
    editor.set_field_format('Active Finish Time', 'n#,##0.00"s";-#,##0.00"s"')


def add_views(editor):
    editor.add_worksheet('Race')
    track_x, runner_x, y = 'MIN(Track X)', 'MIN(Active Runner X)', 'MIN(Track Y)'
    colors = dict(zip((f'Lane {i}' for i in range(1, 7)),
                      ('#12498b', '#bd153c', '#087d97', '#ad4893', '#05735d', '#af4900'), strict=True))
    editor.configure_layered_chart(
        'Race', columns=[track_x, runner_x], rows=[y], axis_shelf='columns', synchronized=True,
        panes=[
            {'axis': track_x, 'mark_type': 'Line', 'path': 'Audit Marker', 'detail': 'Lane Label',
             'mark_style': {'size': '0.12', 'mark-color': '#a45346', 'has-stroke': 'false',
                            'mark-transparency': '30', 'mark-labels-show': 'false'}},
            {'axis': runner_x, 'mark_type': 'Shape', 'color': 'Lane Label', 'shape': 'Lane Label',
             'label': 'ATTR(Active Runner Label)', 'labels': ['MIN(Active Finish Time)'],
             'tooltip': ['ATTR(Runner)', 'MIN(Lane Time)', 'ATTR(Record Category)'],
             'mark_style': {'shape': 'Custom/W31 Runner.png', 'size': '1.15', 'has-stroke': 'true', 'stroke-color': '#ffffff',
                            'mark-labels-show': 'true', 'mark-labels-cull': 'false'}},
        ],
    )
    editor.set_datasource_color_palette('Lane Label', colors)
    editor.configure_custom_tooltip('Race', [{'text': ''}], pane_index=0)
    editor.configure_custom_label('Race', [{'field': 'ATTR(Active Runner Label)', 'fontcolor': '#ffffff', 'bold': True},
                                           {'text': '  '}, {'field': 'MIN(Active Finish Time)', 'fontcolor': '#ffffff'}],
                                  pane_index=1)
    editor.configure_custom_tooltip('Race', [
        {'field': 'Lane Label', 'bold': True, 'fontsize': 12}, {'text': '\n'},
        {'field': 'ATTR(Runner)', 'bold': True}, {'text': ' | '}, {'field': 'MIN(Lane Time)'},
        {'text': '\n'}, {'field': 'ATTR(Record Category)'},
    ], pane_index=1)
    editor.configure_worksheet_style(
        'Race', background_color='#7b3128', hide_gridlines=True, hide_zeroline=True,
        hide_axes=True, hide_borders=True, hide_table_dividers=True,
        panes_style=[{}, {'cell_style': {'text-align': 'right', 'vertical-align': 'center'}}],
        axis_style={'encodings': [
            {'field': track_x, 'scope': 'cols', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 500},
            {'field': runner_x, 'scope': 'cols', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 500,
             'fold': True, 'synchronized': True},
            {'field': y, 'scope': 'rows', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 288},
        ]},
        table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
    )

    editor.add_worksheet('Playback')
    x = 'MIN(X to Plot)'
    editor.configure_layered_chart(
        'Playback', columns=[x], rows=[y], axis_shelf='columns',
        panes=[{'axis': x, 'mark_type': 'Shape', 'color': 'Lane Label', 'shape': 'Lane Label', 'detail': 'Audit Marker',
                'label': 'ATTR(Runner Label)', 'labels': ['MIN(Finish Time)'],
                'tooltip': ['ATTR(Runner)', 'MIN(Lane Time)', 'ATTR(Record Category)'],
                'mark_style': {'shape': 'Custom/W31 Runner.png', 'size': '1.15', 'mark-labels-show': 'true', 'mark-labels-cull': 'false'}}],
    )
    editor.configure_custom_label('Playback', [{'field': 'ATTR(Runner Label)', 'fontcolor': '#ffffff', 'bold': True},
                                               {'text': '  '}, {'field': 'MIN(Finish Time)', 'fontcolor': '#ffffff'}])
    editor.configure_custom_tooltip('Playback', [
        {'field': 'Lane Label', 'bold': True}, {'text': '\n'}, {'field': 'ATTR(Runner)'},
        {'text': ' | '}, {'field': 'MIN(Lane Time)'}, {'text': '\n'}, {'field': 'ATTR(Record Category)'},
    ])
    editor.configure_worksheet_style(
        'Playback', background_color='#7b3128', hide_gridlines=True, hide_zeroline=True,
        hide_axes=True, hide_borders=True, hide_table_dividers=True,
        panes_style=[{'cell_style': {'text-align': 'right', 'vertical-align': 'center'}}],
        axis_style={'encodings': [
            {'field': x, 'scope': 'cols', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 500},
            {'field': y, 'scope': 'rows', 'class': '0', 'range-type': 'fixed', 'min': 0, 'max': 288},
        ]},
        table_formats=[{'attr': 'show-null-value-warning', 'value': 'false'}],
    )

    editor.set_pages_shelf('Playback', ['Audit Marker'])

    editor.add_worksheet(CONTROLS)
    editor.configure_layered_chart(
        CONTROLS, columns=['Control Position'],
        panes=[{'mark_type': 'Text', 'label': 'Control Label', 'detail': 'MIN(Control Target)',
                'detail_extra': ['Clear From', 'Clear To']}],
        filters=[{'column': 'Control Lane', 'values': ['1']},
                 {'column': 'Control Position', 'values': ['0', '1', '2', '3']}],
    )
    editor.configure_custom_label(CONTROLS, [{'field': 'Control Label', 'bold': True, 'fontcolor': '#245b76'}])
    editor.configure_custom_tooltip(CONTROLS, [{'text': ''}])
    editor.configure_worksheet_style(
        CONTROLS, hide_row_label='Control Position', hide_col_field_labels=True, hide_borders=True,
        hide_table_dividers=True, pane_cell_style={'text-align': 'center', 'vertical-align': 'center'},
    )

    editor.add_worksheet('Data')
    measures = [f'MIN({field})' for field in METRICS]
    editor.configure_chart('Data', mark_type='Text', columns=['Measure Names'], label='Measure Values',
                           measure_values=measures, rows=['Event', 'Audit Lane', 'Audit Marker', 'Start to End Distance',
                                                         'Audit X End', 'Audit X Start', 'Audit Y  Start', 'Audit Y End'])
    editor.set_measure_name_aliases('Data', dict(zip(measures, METRICS, strict=True)))


def add_dashboard(editor):
    def zone(kind, x, y, width, height, **options):
        return {'type': kind, 'absolute': {'x': x, 'y': y, 'w': width, 'h': height}, **options}

    def text(content, y, height, size):
        return zone('text', 0, y, 100000, height,
                    runs=[{'text': content, 'font_size': size, 'font_color': '#282524', 'align': 'center'}])

    title = text("How do you compare against the world's best 100m runners?", 0, 6500, 24)
    subtitle = text('Input your own times to see how competitive you are!', 6500, 4000, 14)
    inputs = [zone('paramctrl', 1600 + i * 16800, 11200, 15700, 9400, parameter=name, mode='type_in')
              for i, (name, _) in enumerate(PARAMETERS)]
    footer = [text('CHALLENGE BY: Donna Coles     |     #WOW2024 · WEEK 31     |     INSPIRED BY: James Newton',
                   93800, 3300, 10), text('workout-wednesday.com/2024w31tab/', 97100, 2600, 9)]
    editor.add_dashboard(PLAYBACK, width=1000, height=800, worksheet_names=['Playback'],
                         layout={'type': 'container', 'direction': 'floating', 'children': [
                             title, subtitle, *inputs,
                             zone('currpage', 71500, 11200, 26800, 12000, worksheets=['Playback'],
                                  show_slider=True, initial_page=0, loop=False),
                             zone('worksheet', 3500, 27000, 93000, 66960, name='Playback', show_title=False, fit='entire'),
                             *footer,
                         ]})
    zones = [
        title, subtitle, *inputs,
        zone('paramctrl', 71500, 11200, 26800, 9400, parameter='Race Marker', mode='slider'),
        zone('navigation_button', 1600, 20700, 18700, 4900, target_dashboard=PLAYBACK,
             caption='Open playback', font_color='#ffffff', background_color='#7b3128'),
        zone('worksheet', 56000, 20700, 42400, 4900, name=CONTROLS, show_title=False, fit='entire'),
        zone('worksheet', 3500, 27000, 93000, 66960, name='Race', show_title=False, fit='entire'),
        *footer,
    ]
    editor.add_dashboard(DASHBOARD, width=1000, height=800, worksheet_names=['Race', CONTROLS],
                         layout={'type': 'container', 'direction': 'floating', 'children': zones})
    editor.add_dashboard_action(
        DASHBOARD, 'parameter', source_sheet=CONTROLS, event_type='on-select', caption='Set race frame',
        source_field='MIN(Control Target)', target_parameter='Race Marker', clear_behavior='keep-current',
    )
    editor.add_dashboard_action(
        DASHBOARD, 'filter', source_sheet=CONTROLS, target_sheet=CONTROLS, event_type='on-select',
        caption='Clear control selection', field_mappings={'Clear From': 'Clear To'}, clear_behavior='show-all',
    )
    editor.set_worksheet_hidden('Race')
    editor.set_worksheet_hidden('Playback')
    editor.set_worksheet_hidden(CONTROLS)
    editor.set_active_dashboard(DASHBOARD)


def build():
    if __version__ != '0.29.0a4':
        raise RuntimeError(f'Expected cwtwb 0.29.0a4, got {__version__}')
    entry, = json.loads((HERE / 'inputs/source-lock.json').read_bytes())['extracted_data']
    source = HERE / entry['file']
    if hashlib.sha256(source.read_bytes()).hexdigest() != entry['sha256']:
        raise ValueError('Locked race extract hash mismatch')
    editor = TWBEditor('')
    editor.set_hyper_connection(str(source))
    configure_fields(editor)
    add_views(editor)
    add_art(editor)
    add_dashboard(editor)
    OUTPUT.parent.mkdir(exist_ok=True)
    editor.save(OUTPUT, validate=False)
    return OUTPUT


if __name__ == '__main__':
    print(build())
