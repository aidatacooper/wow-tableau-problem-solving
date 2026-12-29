"""Swap two embedded sport assignments in memory only and verify rejection."""
from copy import deepcopy
from unittest.mock import patch
from cwtwb.validator import load_workbook_root, validate_against_schema
import verify_replication as case


def check():
    package = case.HERE / 'outputs/replicated-workbook.twbx'
    _, icons = case.locked_inputs()
    case.check_structure(package, icons)
    bad = deepcopy(load_workbook_root(package))
    first, second, *_ = bad.xpath('//encoding[@attr="shape"]/map')
    left, right = first.get('to'), second.get('to')
    assert left != right
    first.set('to', right)
    second.set('to', left)
    assert not validate_against_schema(bad).errors
    with patch.object(case, 'load_workbook_root', return_value=bad):
        try:
            case.check_structure(package, icons)
        except AssertionError:
            print('PASS rejected a swap of two sport icons with all PNGs still present')
        else:
            raise AssertionError('An incorrect assignment passed verification')


if __name__ == '__main__':
    check()
