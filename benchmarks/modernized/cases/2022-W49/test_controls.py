"""Mutation tests use in-memory copies of the newly generated map."""
from copy import deepcopy

from cwtwb.validator import load_workbook_root
from verify_replication import OUTPUT, verify_chart


def verify():
    root = load_workbook_root(OUTPUT)
    verify_chart(root)
    for pane_index in (1, 3):
        for fault in ('missing-color-grain', 'wrong-source', 'stale-run', 'wrong-encoding'):
            broken = deepcopy(root)
            table = broken.find('worksheets/worksheet[@name="Map"]/table')
            pane = table.findall('panes/pane')[pane_index]
            encoded = pane.find('encodings/tooltip')
            raw = pane.find('encodings/color')
            run = pane.findall('customized-tooltip/formatted-text/run')[1]
            if fault == 'missing-color-grain':
                raw.set('column', encoded.get('column'))
            if fault == 'wrong-source':
                ref = '[Other].[attr:Segment:nk]'
                run.text = f'<{ref}>'
                encoded.set('column', ref)
            if fault == 'stale-run':
                run.text = f"<{raw.get('column')}>"
            if fault == 'wrong-encoding':
                encoded.set('column', raw.get('column'))
            try:
                verify_chart(broken)
            except AssertionError:
                continue
            raise AssertionError((pane_index, fault))
    print("PASS: eight rejected segment-grain, data source and tooltip faults")


if __name__ == '__main__':
    verify()
