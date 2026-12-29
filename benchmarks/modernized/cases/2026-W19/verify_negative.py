"""Reject a valid workbook schema with the wrong line path. No package is written."""
from copy import deepcopy
from cwtwb.validator import load_workbook_root, validate_against_schema
import verify_replication as case


def check():
    original = load_workbook_root(case.PACKAGE)
    case.workbook(original)
    bad = deepcopy(original)
    path, = bad.xpath('//pane[mark/@class="Line"]/encodings/path')
    other, = bad.xpath('//pane[mark/@class="Shape"]/encodings/lod/@column')
    assert path.get('column') != other
    path.set('column', other)
    assert not validate_against_schema(bad).errors
    try:
        case.workbook(bad)
    except AssertionError:
        print('PASS rejected a customer-ID path instead of guide positions')
    else:
        raise AssertionError('An incorrect path passed verification')


if __name__ == '__main__':
    check()
