"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from cwtwb import TWBEditor
from tableauhyperapi import (
    Connection,
    CreateMode,
    HyperProcess,
    Inserter,
    SqlType,
    TableDefinition,
    TableName,
    Telemetry,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs/replicated-workbook.twbx"


def extract(source, target, fields, records):
    types = {
        "s": SqlType.text(),
        "d": SqlType.date(),
        "n": SqlType.double(),
        "i": SqlType.big_int(),
    }
    table = TableDefinition(
        TableName("Extract", "Extract"),
        [TableDefinition.Column(k, types[t]) for k, t in fields],
    )
    with Connection(
        source.endpoint, str(target), CreateMode.CREATE_AND_REPLACE
    ) as dest:
        dest.catalog.create_schema("Extract")
        dest.catalog.create_table(table)
        with Inserter(dest, table) as insert:
            insert.add_rows(records)
            insert.execute()


def zone(kind, x, y, w, h, **opts):
    return dict(
        type=kind,
        absolute=dict(
            x=round(100000 * x / W),
            y=round(100000 * y / H),
            w=round(100000 * w / W),
            h=round(100000 * h / H),
        ),
        **opts,
    )


def text(title, x, y, w, h, size=12, color="#253342"):
    return zone(
        "text",
        x,
        y,
        w,
        h,
        runs=[
            dict(
                text=title,
                font_alignment="0",
                bold=title
                in ["Sales Timeline", "Order Detail", "Sales & Profit by Subcategory"],
                font_size=size,
                font_color=color,
            )
        ],
        style={"background-color": "#f5f5f5" if y < 100 else "#ffffff"},
    )


def sheet(name, x, y, w, h):
    return zone("worksheet", x, y, w, h, name=name, show_title=False, fit="entire")


def dashboard(e, zones):
    e.add_dashboard(
        DASH, W, H, layout=dict(type="container", direction="floating", children=zones)
    )
    e.set_active_dashboard(DASH)


def build():
    (lock,) = json.loads((ROOT / "inputs/source-lock.json").read_bytes())[
        "extracted_data"
    ]
    path = ROOT / lock["file"]
    if sha256(path.read_bytes()).hexdigest() != lock["sha256"]:
        raise ValueError("Input checksum changed")
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT.parent) as tmp:
        target = Path(tmp) / "model.hyper"
        with HyperProcess(
            Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}
        ) as hp:
            with Connection(hp.endpoint, str(path)) as db:
                names = model(hp, db, target)
        editor = connect(target)
        render(editor, names)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor("")
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 1300, 1000, "Profile"
METRICS = ["Sales", "Profit", "Margin", "Orders", "Discounts", "Units"]


def model(hp, db, target):
    orders, returns = [
        next(t for t in db.catalog.get_table_names("Extract") if key in str(t))
        for key in ["Orders_", "Returns_"]
    ]
    import statistics
    from decimal import Decimal

    q = f"""SELECT o."Customer Name",o."Customer ID",o."Segment",o."Order ID",CAST(o."Order Date" AS DATE), o."City"||', '||o."State/Province",o."Ship Mode",
    CASE WHEN r."Order ID" IS NULL THEN 'No' ELSE 'Yes' END,o."Sub-Category",o."Sales",o."Profit",o."Quantity",o."Discount"
    FROM {orders} o LEFT JOIN (SELECT DISTINCT "Order ID" FROM {returns} WHERE "Returned"='Yes') r ON o."Order ID"=r."Order ID" """
    lines = db.execute_list_query(q)
    groups = defaultdict(list)
    for row in lines:
        row[4] = row[4].to_date()
        for j in (9, 10, 12):
            row[j] = Decimal(str(round(float(row[j]), 8)))
        groups[row[0]].append(row)

    def stats(rows):
        sales, profit, qty, discount = [
            sum(r[j] for r in rows) for j in (9, 10, 11, 12)
        ]
        return (
            sales,
            profit,
            profit / sales,
            len(set(r[3] for r in rows)),
            discount / len(rows),
            int(qty),
        )

    totals = {n: stats(rows) for n, rows in groups.items()}
    med = [statistics.median(v) for v in zip(*totals.values())]
    ranks = [
        {
            n: j
            for j, n in enumerate(
                sorted(groups, key=lambda n: (-round(totals[n][i], 10), n)), 1
            )
        }
        for i in range(6)
    ]

    def fmt(i, v):
        if i < 2:
            return ("-" if v < 0 else "") + f"${abs(v):,.0f}"
        if i in [2, 4]:
            return f"{v:.1%}"
        return f"{v:g}"

    overall = f"All orders: {stats(lines)[2]:.1%}"
    records = []
    for n, rows in groups.items():
        dates = [r[4] for r in rows]
        subtitle = (
            " / ".join(sorted(set(r[1] for r in rows)))
            + " | Segment: "
            + " / ".join(sorted(set(r[2] for r in rows)))
            + f" | {min(dates):%Y-%m} - {max(dates):%Y-%m}"
        )
        cards = []
        for i, v in enumerate(totals[n]):
            cards.extend(
                [
                    fmt(i, v),
                    f"#{ranks[i][n]} of {len(groups)}",
                    "Total Median: " + fmt(i, med[i]),
                ]
            )
        sub = defaultdict(Decimal)
        for r in rows:
            sub[r[8]] += r[9]
        for r in rows:
            records.append(
                [
                    n,
                    "Customer Profile for: " + n,
                    subtitle,
                    *cards,
                    r[3],
                    r[4],
                    r[4].strftime("%m/%d/%Y"),
                    r[5],
                    r[6],
                    r[7],
                    r[8],
                    float(r[9]),
                    float(r[10]),
                    f"{sub[r[8]] / totals[n][0]:.1%}",
                    1,
                    overall,
                ]
            )
    fields = [("Customer", "s"), ("Heading", "s"), ("Info", "s")] + [
        (k + b, "s") for k in METRICS for b in ["Value", "Rank", "Median"]
    ]
    fields += [
        ("Order ID", "s"),
        ("Day", "d"),
        ("Order Date", "s"),
        ("Ship To", "s"),
        ("Ship Mode", "s"),
        ("Returned", "s"),
        ("Subcategory", "s"),
        ("Revenue", "n"),
        ("Earnings", "n"),
        ("Share", "s"),
        ("Point", "i"),
        ("GlobalMargin", "s"),
    ]
    extract(hp, target, fields, records)
    return sorted(groups)


def render(e, names):
    e.add_parameter(
        "Select a Customer",
        datatype="string",
        domain_type="list",
        allowed_values=names,
        default_value="Sean Miller",
    )
    e.add_calculated_field(
        "Selected",
        "IF [Customer] = [Parameters].[Select a Customer] THEN 'Yes' ELSE 'No' END",
        datatype="string",
        role="dimension",
    )
    for k in ["Revenue", "Earnings"]:
        e.set_field_format(k, "c$#,##0")
    e.set_field_format("Day", 'dyyyy "Q"q')
    filters = [dict(column="Selected", values=["Yes"])]

    def panel(y, h):
        return zone(
            "empty",
            20,
            y,
            1260,
            h,
            style={"background-color": "#ffffff"},
            corner_radius=20,
        )

    zones = [
        zone("empty", 0, 0, W, H, style={"background-color": "#f5f5f5"}),
        panel(349, 92),
        panel(461, 234),
        panel(715, 265),
        text(
            "#WOW2026 | week 50 | Let’s build a Customer Profile",
            309,
            9,
            948,
            46,
            20,
            "#666666",
        ),
        zone(
            "paramctrl",
            14,
            59,
            270,
            48,
            style={"background-color": "#f5f5f5"},
            parameter="Select a Customer",
            mode="compact",
        ),
    ]

    def chart(name, **kw):
        e.add_worksheet(name)
        e.configure_chart(name, filters=filters, **kw)

    def label(k, size, bold=False):
        return dict(field=k, fontsize=size, bold=bold, fontcolor="#333333")

    def card(name, x, y, w, h, fields, runs, align):
        chart(name, mark_type="Text", label=fields[0], tooltip=fields[1:] or None)
        e.configure_custom_label(name, runs)
        e.configure_worksheet_style(
            name,
            hide_axes=True,
            hide_gridlines=True,
            disable_tooltip=True,
            pane_cell_style={"text-align": align, "vertical-align": "center"},
            pane_datalabel_style={"text-align": align, "vertical-align": "center"},
        )
        shade = "#f5f5f5" if y < 195 else "#ffffff"
        e.configure_worksheet_style(name, background_color=shade)
        zones.append(
            dict(
                sheet(name, x, y, w, h),
                corner_radius=20 if y > 195 else 0,
                style={"background-color": shade},
            )
        )

    card(
        "Customer Details",
        16,
        111,
        1235,
        38,
        ["Heading"],
        [label("Heading", 16)],
        "left",
    )
    card("Customer Info", 16, 151, 1235, 38, ["Info"], [label("Info", 11)], "left")
    for i, k in enumerate(METRICS):
        v, r, m = [k + b for b in ("Value", "Rank", "Median")]
        runs = [
            dict(text="TOTAL " + k.upper() + "\n", fontsize=10, bold=True),
            label(v, 18, True),
            dict(text="\n"),
            label(r, 12),
            dict(text="\n"),
            label(m, 11),
        ]
        if k == "Margin":
            runs.extend([dict(text="\n"), label("GlobalMargin", 10)])
        card(
            k,
            20 + i * 213,
            199,
            194,
            130,
            [v, r, m] + (["GlobalMargin"] if k == "Margin" else []),
            runs,
            "center",
        )
    chart(
        "Timeline",
        mark_type="Circle",
        columns=["EXACTDATE(Day)"],
        rows=["MIN(Point)"],
        tooltip=["Customer", "Order Date", "SUM(Revenue)", "SUM(Earnings)"],
    )
    e.configure_custom_tooltip(
        "Timeline",
        [
            dict(text="Customer Name: "),
            dict(field="Customer"),
            dict(text="\nOrder Date: "),
            dict(field="Order Date"),
            dict(text="\nSales: $"),
            dict(field="SUM(Revenue)"),
            dict(text="\nProfit: $"),
            dict(field="SUM(Earnings)"),
        ],
    )
    e.configure_worksheet_style(
        "Timeline",
        hide_gridlines=True,
        hide_zeroline=True,
        pane_mark_style={"mark-color": "#000000"},
        axis_style={
            "encodings": [
                {
                    "field": "EXACTDATE(Day)",
                    "scope": "cols",
                    "type": "space",
                    "attr": "space",
                    "class": "0",
                    "field-type": "quantitative",
                    "major-origin": "#2024-01-01#",
                    "major-units": "quarters",
                    "major-spacing": "1.0",
                    "minor-origin": "#2024-01-01#",
                    "minor-units": "months",
                    "minor-spacing": "1.0",
                }
            ],
            "per_field": [
                dict(field="MIN(Point)", scope="rows", attr="display", value="false"),
                dict(field="EXACTDATE(Day)", scope="cols", attr="title", value=""),
            ],
        },
    )
    zones.extend(
        [
            text("Sales Timeline", 24, 364, 420, 26, 10),
            sheet("Timeline", 22, 390, 1256, 51),
        ]
    )
    chart(
        "Treemap",
        mark_type="Square",
        size="SUM(Revenue)",
        color="SUM(Earnings)",
        label="Subcategory",
        tooltip=["SUM(Revenue)", "Share"],
    )
    e.configure_custom_label(
        "Treemap",
        [
            dict(field="Subcategory"),
            dict(text="\nSales: "),
            dict(field="SUM(Revenue)"),
            dict(text=" ("),
            dict(field="Share"),
            dict(text=")\nProfit: "),
            dict(field="SUM(Earnings)"),
        ],
    )
    zones.extend(
        [
            text("Sales & Profit by Subcategory", 24, 478, 460, 25, 10),
            text("sized by sales | colored by profit", 24, 502, 490, 24, 10),
            sheet("Treemap", 22, 529, 1256, 164),
        ]
    )
    e.configure_custom_tooltip(
        "Treemap",
        [
            dict(field="Subcategory"),
            dict(text="\nSales: $"),
            dict(field="SUM(Revenue)"),
            dict(text=" ("),
            dict(field="Share"),
            dict(text=")\nProfit: "),
            dict(field="SUM(Earnings)"),
        ],
    )
    columns = ["Order ID", "Order Date", "Ship To", "Ship Mode", "Returned"]
    amounts = ["SUM(Revenue)", "SUM(Earnings)"]
    chart(
        "Order Detail",
        mark_type="Text",
        rows=columns,
        columns=["Measure Names"],
        measure_values=amounts,
        tooltip=["Customer", *amounts],
    )
    e.configure_custom_tooltip(
        "Order Detail",
        [
            dict(text="Customer Name: "),
            dict(field="Customer"),
            dict(text="\nOrder Date: "),
            dict(field="Order Date"),
            dict(text="\nSales: $"),
            dict(field="SUM(Revenue)"),
            dict(text="\nProfit: $"),
            dict(field="SUM(Earnings)"),
        ],
    )
    e.set_measure_name_aliases("Order Detail", dict(zip(amounts, ["Sales", "Profit"])))
    e.configure_worksheet_style(
        "Order Detail",
        pane_cell_style={"font-size": "9", "text-align": "right"},
        header_formats=[dict(field="Returned", attr="height", value="36")]
        + [
            dict(field=k, attr="width", value=str(w))
            for k, w in zip(columns, [120, 90, 184, 128, 80])
        ],
    )
    zones.extend(
        [
            text("Order Detail", 24, 729, 250, 28, 10),
            dict(sheet("Order Detail", 22, 762, 765, 205), fit="width"),
        ]
    )
    dashboard(e, zones)


if __name__ == "__main__":
    build()
