"""Recalculate sales and profit ratios for every business key in the locked extract."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from math import fsum, isclose
from pathlib import Path
from tempfile import TemporaryDirectory

from tableauhyperapi import Connection, HyperProcess, Telemetry

HERE = Path(__file__).resolve().parent


def amounts(rows):
    sales = fsum(s for s, _ in rows)
    profit = fsum(p for _, p in rows)
    return sales, profit, profit / sales if sales else None


def recalculate(output):
    source, = json.loads((HERE / 'inputs/source-lock.json').read_text(encoding='utf-8'))['extracted_data']
    extract = HERE / source['file']
    assert hashlib.sha256(extract.read_bytes()).hexdigest() == source['sha256']
    with TemporaryDirectory() as logs, HyperProcess(
        Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_dir': logs}
    ) as process, Connection(process.endpoint, extract) as connection:
        rows = connection.execute_list_query('''
            SELECT EXTRACT(YEAR FROM "Order Date")::INTEGER, "Region", "Category", "Sub-Category",
                   "Product Name", "Sales", "Profit" FROM "Extract"."Extract"
        ''')
        source_sales, source_profit = connection.execute_list_query(
            'SELECT SUM("Sales"), SUM("Profit") FROM "Extract"."Extract"'
        )[0]

    records = defaultdict(list)
    region_records = defaultdict(list)
    for year, region, category, subcategory, product, sales, profit in rows:
        visible_subcategory = subcategory if category == 'Technology' else ''
        records['bubble', product, region, category, visible_subcategory, 'Total'].append((sales, profit))
        records['detail', product, region, category, subcategory, year].append((sales, profit))
        records['detail', product, region, category, subcategory, 'Total'].append((sales, profit))
        region_records[region, product].append((sales, profit))

    ranks = {}
    for region in sorted({region for region, _ in region_records}):
        ratios = [(amounts(values)[2], product) for (reg, product), values in region_records.items() if reg == region]
        for rank, (_, product) in enumerate(sorted(ratios), start=1):
            ranks[region, product] = rank

    for view, time_grain in [('bubble', 'Total'), ('detail', 'Total')]:
        values = [amounts(v) for k, v in records.items() if k[0] == view and k[-1] == time_grain]
        assert isclose(fsum(v[0] for v in values), source_sales, rel_tol=1e-12)
        assert isclose(fsum(v[1] for v in values), source_profit, rel_tol=1e-12)
    assert len(rows) == 10194
    assert sorted({row[0] for row in rows}) == [2021, 2022, 2023, 2024]
    products = len({row[4] for row in rows})

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(('view', 'product_name', 'region', 'category', 'subcategory', 'year',
                         'sales', 'profit', 'profit_ratio', 'product_rank_within_region'))
        for key, values in sorted(records.items(), key=lambda item: (*item[0][:-1], str(item[0][-1]))):
            _, product, region, *_ = key
            writer.writerow((*key, *amounts(values), ranks[region, product]))

    summary = {'orders': len(rows), 'products': products, 'sales': source_sales, 'profit': source_profit,
               'bubble_keys': sum(k[0] == 'bubble' for k in records),
               'detail_year_keys': sum(k[0] == 'detail' and k[-1] != 'Total' for k in records),
               'detail_total_keys': sum(k[0] == 'detail' and k[-1] == 'Total' for k in records),
               'region_product_keys': len(region_records), 'csv_sha256': hashlib.sha256(output.read_bytes()).hexdigest()}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'evidence/recalculated-by-key.csv')
    recalculate(parser.parse_args().output)
