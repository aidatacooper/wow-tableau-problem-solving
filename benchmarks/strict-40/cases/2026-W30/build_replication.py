"""Build the dashboard from its locked Hyper input, without a reference workbook."""

import json
from collections import defaultdict
from datetime import date, timedelta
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
    return zone("text", x, y, w, h, text=title, font_size=size, font_color=color)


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
                model(hp, db, target)
        editor = connect(target)
        render(editor)
        candidate = Path(tmp) / OUT.name
        editor.save(candidate)
        candidate.replace(OUT)
    print(OUT)


def connect(target):
    e = TWBEditor("")
    e.set_hyper_connection(str(target))
    return e


W, H, DASH = 1500, 800, "Career Ladder"
ROUNDS = "Q1 Q2 Q3 R128 R64 R32 R16 QF SF F".split()
SLAMS = {"Australian Open", "Roland Garros", "Wimbledon", "US Open"}
PALETTE = {"Hard": "#4689bb", "Clay": "#cc7052", "Grass": "#479878"}
BLUES = ["#09284f","#163d6d","#255283","#306696","#427eaa",
         "#5893b9","#79accb","#95bed9","#add3e6","#c2e0ef"]


def model(hp, db, target):
    events = defaultdict(list)
    for dt, name, surface, rnd, rank, match, score in db.execute_list_query(
        'SELECT "Date","Tournament","Surface","Round","Rank","Match","Score" '
        'FROM "Extract"."Extract"'
    ):
        if rnd == "RR":
            continue
        result = " ".join(match.split())
        won = int("Sinner" in result.split(" d.")[0])
        events[(str(dt), name, surface)].append(
            (ROUNDS.index(rnd), rank, won, f"{rnd}   {result}   {score or ''}")
        )
    rows = []
    for index, ((day,name,surface), matches) in enumerate(sorted(events.items()),1):
        finish, rank, win, _ = max(matches)
        title = int(finish == 9 and win)
        slam = int(name in SLAMS)
        key = day + "   " + name
        rank10 = str(rank) if rank and rank <= 10 else "Outside"
        results = {n:(won, desc) for n, _, won, desc in matches}
        assert len(results) == len(matches)
        for n, rnd in enumerate(ROUNDS):
            won, desc = results.get(n, (0, None))
            rows.append((key, surface, "Major" if slam else "Tour",
                         f"{10-n:02d}   {rnd}", ROUNDS[finish],
                         surface if n <= finish else "Empty",
                         "★" if title and n == 9 else "", rank10, rank, 1,
                         desc, int(n==0), int(bool(desc)), won,
                         title if n==9 else 0, title*slam if n==9 else 0,
                         f'{10-n:02d}   {desc}' if desc else '', 'Yes' if desc else 'No',f'{index:03d}', 'Top 10'))
    extract(hp, target, [
        ("Event","s"), ("Surface","s"), ("Series","s"), ("Stage","s"),
        ("Reached","s"), ("Band","s"), ("Champion","s"), ("Shade","s"),
        ("Ranking","i"), ("Unit","i"), ("Result","s"),
        ("Events","i"),("Matches","i"),("Wins","i"),("Titles","i"),
        ("Majors","i"),("Summary","s"),("Played","s"), ("Sequence","s"), ("Rank label","s")], rows)


def render(e):
    zones = [text("JANNIK SINNER    /    Tournament ladder", 22, 8, 820, 64, 23)]
    for i,(name,values) in enumerate([("Scope", ["All events","Grand Slams"]),
                                       ("Court", ["All surfaces", *PALETTE])]):
        e.add_parameter(name, datatype="string", domain_type="list",
                        allowed_values=values, default_value=values[0])
        zones.append(zone("paramctrl",970+260*i,12,233,59,parameter=name, mode="compact"))
    e.add_calculated_field("Keep", """([Parameters].[Scope]='All events' OR [Series]='Major')
        AND ([Parameters].[Court]='All surfaces' OR [Surface]=[Parameters].[Court])""",
        datatype="boolean", role="dimension")
    filt = [{"column":"Keep","values":[True]}]
    for i, (name, heading) in enumerate(zip(
            ["Events","Matches","Wins","Titles","Majors"],
            ["Tournaments","Matches","Wins","Titles","Grand Slam titles"])):
        e.add_worksheet(name)
        e.configure_chart(name,mark_type="Text",label=f"SUM({name})", filters=filt)
        e.configure_worksheet_style(name,hide_gridlines=True,hide_table_dividers=True,
            pane_datalabel_style={"font-size":"22","font-weight":"bold","color":"#153b62"})
        zones += [text(heading,50+295*i,80,278,32,12),sheet(name,22+295*i,112,167,53)]
    e.add_worksheet("Results")
    e.configure_chart("Results",mark_type="Text",rows=["Summary"],label="Champion",
                      filters=[{"column":"Played","values":["Yes"]}])
    e.configure_worksheet_style("Results",hide_row_field_labels=True,
                                  header_formats=[dict(field="Summary",attr="width",value="449")],
                                  hide_table_dividers=True, hide_gridlines=True)
    for j,(name,color,palette) in enumerate([
        ("Ladder","Band",{**PALETTE,"Empty":"#f4f6f8"}),
        ("World rank","Shade",{**{str(i+1):col for i,col in enumerate(BLUES)},"Outside":"#f1f5f9"})]):
        e.add_worksheet(name)
        e.configure_chart(name,mark_type="Bar",columns=["Sequence"],detail="Event",
            rows=["Stage","MIN(Unit)"] if not j else ["Rank label","MIN(Unit)"],
            color=color,color_map=palette,filters=filt,
            tooltip=["Reached","MIN(Ranking)","Surface"],
            **({"label":"Champion"} if not j else {}))
        e.configure_worksheet_style(name, hide_axes=True, hide_table_dividers=True,hide_gridlines=True,
            hide_col_field_labels=True,hide_row_field_labels=True,hide_zeroline=True,
            header_formats=[dict(field="Rank label" if j else "Stage",attr="width",value="75"),dict(height_header=31)],
            pane_mark_style={"size":"0.95"},
            pane_datalabel_style={"font-size":"7","color":"#10243a"},
            axis_style={"per_field":[dict(field=f,scope=s,attr="display",value="false")
                                     for f,s in [("Event","cols"),("MIN(Unit)","rows")]]})
        parts = [{"field":"Event","bold":True},{"text":"\n"},{"field":"Surface"},
                 {"text":"    Reached: "},{"field":"Reached"},
                 {"text":"    World rank: "},{"field":"MIN(Ranking)"}]
        if not j:
            parts += [{"text":"\n"},{"sheet":{"name":"Results","filter_fields":["Event"],
                                                "maxwidth":560,"maxheight":286}}]
        e.configure_custom_tooltip(name,parts)
    zones += [text("★   Title",28,171,160,33,12),
              *[text("■   "+k,200+i*125,171,120,33,12,c) for i,(k,c) in enumerate(PALETTE.items())],
              text("Earliest → latest     /     Hover over a tournament for every match",794,171,690,33,11),
              sheet("Ladder",20,209,1460,421),sheet("World rank",20,632,1460,78),
              text("World ranking   /   Darker blue indicates a higher rank",23,712,680,36,12),
              text("Workout Wednesday   •   2026 W30       /       Source   Tennis Abstract       /       Round robins excluded",23,757,1370,31,10)]
    dashboard(e,zones)


if __name__ == "__main__":
    build()
