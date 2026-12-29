"""Check equivalent zone declarations and reject conflicting or wrong targets."""
from copy import deepcopy

from cwtwb.validator import load_workbook_root
from verify_replication import PACKAGE, check_button


def verify():
    root = load_workbook_root(PACKAGE)
    source, target = root.findall('dashboards/dashboard')
    target_window = root.find(f"windows/window[@name='{target.get('name')}']")
    target_id = target_window.find("simple-id").get("uuid")
    zone, = [z for z in source.findall('zones/zone') if z.find('button') is not None]
    caption = zone.findtext('button/button-visual-state/caption')
    for attribute in ('type', 'type-v2'):
        valid = deepcopy(zone)
        for key in ('type', 'type-v2'):
            valid.attrib.pop(key, None)
        valid.set(attribute, 'dashboard-object')
        check_button(valid, target_id, caption)
    for fault in ('wrong-object', 'conflicting-types', 'wrong-window', 'wrong-caption'):
        broken = deepcopy(zone)
        if fault == 'wrong-object':
            broken.attrib.pop('type-v2', None)
            broken.set('type', 'empty')
        if fault == 'conflicting-types':
            broken.set('type', 'dashboard-object')
            broken.set('type-v2', 'worksheet')
        if fault == 'wrong-window':
            broken.find('button').set('action', 'tabdoc:goto-sheet window-id="wrong"')
        if fault == 'wrong-caption':
            broken.find('button/button-visual-state/caption').text = 'Wrong destination'
        try:
            check_button(broken, target_id, caption)
        except AssertionError:
            continue
        raise AssertionError(fault)
    print("PASS: two zone spellings and four rejected navigation faults")


if __name__ == '__main__':
    verify()
