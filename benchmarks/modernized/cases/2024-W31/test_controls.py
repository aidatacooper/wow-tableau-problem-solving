"""In-memory negative checks for the race playback and coordinate bindings."""
from copy import deepcopy
from zipfile import ZipFile

from cwtwb.validator import load_workbook_root
from verify_replication import OUTPUT, check_race_bindings


def verify():
    root = load_workbook_root(OUTPUT)
    with ZipFile(OUTPUT) as archive:
        asset, = [n for n in archive.namelist() if n.endswith('.png')]
    check_race_bindings(root, asset)
    for fault in ('wrong-page', 'no-slider', 'shifted-track', 'wrong-shape', 'broken-link', 'initial-frame'):
        copy = deepcopy(root)
        playback = copy.find('worksheets/worksheet[@name="Playback"]/table')
        if fault == 'wrong-page':
            playback.find('pages/column').text = playback.findtext('cols')
        if fault == 'no-slider':
            copy.find('dashboards/dashboard//zone[@type-v2="currpage"]').set('slider', '0')
        if fault == 'shifted-track':
            copy.find('datasources/datasource/mapped-images/mapped-image/mapping').set('left', '5.0')
        if fault == 'wrong-shape':
            playback.find('panes/pane/encodings/shape').set('column', playback.findtext('cols'))
        if fault == 'broken-link':
            copy.find('datasources/datasource/mapped-images/mapped-image').set('expression', 'file:missing.png')
        if fault == 'initial-frame':
            copy.find('windows/window//viewpoint[@name="Playback"]/current-page/multibucket/bucket').text = '3'
        try:
            check_race_bindings(copy, asset)
        except AssertionError:
            continue
        raise AssertionError(fault)
    print('PASS: six rejected playback, initial frame, shape and stadium faults')


if __name__ == '__main__':
    verify()
