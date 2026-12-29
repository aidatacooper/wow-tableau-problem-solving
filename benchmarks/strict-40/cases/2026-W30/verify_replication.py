"""Audit 160 tournament ladders against the match-level source."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import hashlib
import json
import zipfile

from tableauhyperapi import Connection, HyperProcess, Telemetry


def verify():
    base = Path(__file__).resolve().parent
    source, = json.loads((base / "inputs/source-lock.json").read_bytes())["extracted_data"]
    data = base / source["file"]
    assert hashlib.sha256(data.read_bytes()).hexdigest() == source["sha256"]
    with TemporaryDirectory() as tmp, zipfile.ZipFile(base / "outputs/replicated-workbook.twbx") as z:
        doc = ET.fromstring(z.read(next(f for f in z.namelist() if f.endswith(".twb"))))
        assert len(doc.findall("worksheets/worksheet")) == 8
        size = doc.find("dashboards/dashboard/size")
        assert [int(size.get(k)) for k in ("maxwidth","maxheight")] == [1500,800]
        assert "Results" in "".join(doc.find("worksheets/worksheet[@name='Ladder']").itertext())
        model = Path(tmp) / "model.hyper"
        model.write_bytes(z.read(next(f for f in z.namelist() if f.endswith(".hyper"))))
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,parameters={"log_config":""}) as hp:
            with Connection(hp.endpoint,str(data)) as db:
                rows = db.execute_list_query('SELECT * FROM "Extract"."Extract"')
            with Connection(hp.endpoint,str(model)) as db:
                cells = db.execute_list_query('SELECT * FROM "Extract"."Extract"')
    assert len(rows) == 565 and len(cells) == 1600
    games = defaultdict(dict)
    order = "F SF QF R16 R32 R64 R128 Q3 Q2 Q1".split()
    for dt,t,c,r,n,m,s in rows:
        if r == "RR":
            continue
        winner, _, loser = m.partition("d.")
        assert ("Sinner" in winner) != ("Sinner" in loser)
        games[str(dt)+"   "+t][r] = (c,n,int("Sinner" in winner)," ".join(m.split()),s)
    assert len(games) == 160 and sum(map(len,games.values())) == 535
    seen = set()
    for event,c,kind,stage,reached,band,star,tone,n,unit,result,events,matches,wins,titles,majors,summary,played,sequence,legend in cells:
        assert sequence==f"{sorted(games).index(event)+1:03d}" and legend=="Top 10"
        g = games[event]
        r = stage.split()[-1]
        assert (event,r) not in seen
        seen.add((event,r))
        assert reached == min(g,key=order.index)
        assert c == g[reached][0] and n == g[reached][1]
        assert tone == (str(n) if n and n<=10 else "Outside")
        assert band == (c if order.index(r)>=order.index(reached) else "Empty")
        assert matches == int(r in g) and events == int(r=="Q1")
        assert wins == (g[r][2] if r in g else 0)
        if r in g:
            assert played=="Yes" and result in summary and g[r][3] in result and (g[r][4] or "") in result
        assert titles == int(r=="F" and wins) == int(star=="★")
        major = event[13:] in ("Roland Garros","Wimbledon","US Open","Australian Open")
        assert (kind=="Major") == major and majors == major*titles
    for slam in (False, True):
        for surface in ("All","Grass","Hard","Clay"):
            part = [row for row in cells if (not slam or row[2]=="Major")
                    and surface in (row[1],"All")]
            totals = [sum(row[i] for row in part) for i in range(11,16)]
            print(slam, surface, totals)


if __name__ == "__main__":
    verify()
