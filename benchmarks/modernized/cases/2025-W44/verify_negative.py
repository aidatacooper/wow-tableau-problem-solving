"""Prove that a tooltip-only path or a path bound to a prefecture is rejected."""
from copy import deepcopy
from unittest.mock import patch

from cwtwb.validator import load_workbook_root, validate_against_schema
import verify_replication as case


def check():
    case.verify()
    original = load_workbook_root(case.PACKAGE)
    for mode in ('missing', 'wrong field'):
        candidate = deepcopy(original)
        pane, = candidate.xpath('//pane[@generated-title="Spiral"]')
        path, = pane.xpath('./encodings/path')
        if mode == 'missing':
            path.getparent().remove(path)
        else:
            field, = pane.xpath('encodings/lod[contains(@column, "none:Prefecture:nk")]/@column')
            path.set('column', field)
        assert not validate_against_schema(candidate).errors
        with patch.object(case, 'load_workbook_root', return_value=candidate):
            try:
                case.verify()
            except (AssertionError, ValueError):
                print('PASS rejected path:', mode)
            else:
                raise AssertionError(f'Invalid path accepted: {mode}')


if __name__ == '__main__':
    check()
