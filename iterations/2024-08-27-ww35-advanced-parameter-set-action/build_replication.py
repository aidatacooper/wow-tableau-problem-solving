"""Construct the one-sheet Tableau dashboard from the locked display extract."""
from hashlib import sha256
import json
from pathlib import Path

from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
DASH = 'WOW2024 W35'
SHEET = 'Sub-Category Sales'
SELECTED = 'Selected Sub-Category'
SALES = 'SUM(Sales)'


def position(x, y, width, height):
    return {'x': round(x / 900 * 100000), 'y': round(y / 700 * 100000),
            'w': round(width / 900 * 100000), 'h': round(height / 700 * 100000)}


def build(output_path):
    lock = json.loads((HERE / 'inputs/source-lock.json').read_bytes())
    data, = lock['derived_data']
    extract = HERE / data['file']
    if sha256(extract.read_bytes()).hexdigest() != data['sha256']:
        raise ValueError('Display extract SHA-256 does not match the input lock')

    editor = TWBEditor('')
    editor.set_hyper_connection(str(extract))
    editor.add_set(SELECTED, 'Sub-Category', members=['Furnishings'])
    editor.add_calculated_field(
        'Visible Row', f'[Row Section] = "1" OR [{SELECTED}]',
        datatype='boolean', role='dimension', field_type='nominal', validate_formula=False,
    )
    editor.add_calculated_field(
        'Row Label', f'IF [{SELECTED}] THEN "●  " ELSE "○  " END + [Sub-Category]',
        datatype='string', role='dimension', field_type='nominal', validate_formula=False,
    )
    editor.add_calculated_field(
        'Highlight', f'IF [{SELECTED}] THEN "Selected" ELSE "Other" END',
        datatype='string', role='dimension', field_type='nominal', validate_formula=False,
    )
    editor.add_worksheet(SHEET)
    editor.configure_chart(
        SHEET, mark_type='Bar', columns=[SALES], rows=['Row Section', 'Row Label'],
        color='Highlight', color_map={'Selected': '#ff5100', 'Other': '#cdd2da'},
        label=SALES, label_runs=[{'text': '$'}, {'field': SALES}],
        detail='Sub-Category', tooltip=['Sub-Category', SALES],
        filters=[{'column': 'Year', 'values': ['2024'], 'context': True},
                 {'column': 'Visible Row', 'values': [True]}],
        sort_descending=SALES, sort_field='Row Label',
        axis_fixed_range={'scope': 'cols', 'min': 0, 'max': 123000},
    )
    editor.set_field_format('Sales', 'n#,##0;-#,##0')
    editor.configure_worksheet_style(
        SHEET, background_color='#ffffff', hide_axes=True, hide_gridlines=True,
        hide_zeroline=True, hide_borders=True, hide_sort_controls=True,
        hide_row_label='Row Section', hide_row_field_labels=True, hide_col_field_labels=True,
        header_formats=[{'field': 'Row Label', 'width': '184', 'font-size': '12'}],
        table_dividers=[{'scope': 'rows', 'stroke-color': '#e1e1e1', 'stroke-size': '1'}],
    )
    layout = {'type': 'container', 'direction': 'floating', 'style': {'background-color': '#ffffff'},
              'children': [
        {'type': 'text', 'text': '#WOW2024 W35', 'font_size': '20', 'font_color': '#ff5100',
         'absolute': position(23, 32, 800, 31)},
        {'type': 'text', 'text': 'Click a sub-category bar to compare it with the top performer',
         'font_size': '15', 'font_color': '#333333', 'absolute': position(23, 64, 840, 31)},
        {'type': 'empty', 'style': {'background-color': '#f2f2f2'},
         'absolute': position(21, 99, 858, 41)},
        {'type': 'filter', 'worksheet': SHEET, 'field': 'Year', 'mode': 'dropdown',
         'values': 'database', 'show_all': False, 'absolute': position(673, 103, 164, 32)},
        {'type': 'worksheet', 'name': SHEET, 'show_title': False, 'fit': 'entire',
         'absolute': position(31, 150, 838, 492)},
        {'type': 'text', 'text_runs': [{'text': '#WOW2024 W35 | Challenge by @whereismytrain',
                                       'font_alignment': '2', 'font_size': '11', 'font_color': '#777777'}],
         'absolute': position(21, 654, 858, 27)},
    ]}
    editor.add_dashboard(DASH, width=900, height=700, layout=layout, worksheet_names=[SHEET])
    editor.add_dashboard_set_action(
        DASH, source_sheet=SHEET, target_set=SELECTED, event_type='on-select',
        caption='Choose Sub-Category', clear_option='keep-members', single_select=True, selection_mode='assign',
    )
    editor.set_worksheet_hidden(SHEET)
    output_path.parent.mkdir(exist_ok=True)
    editor.save(output_path, validate=False)
    return output_path


if __name__ == '__main__':
    print(build(HERE / 'outputs/replicated-workbook.twbx'))
