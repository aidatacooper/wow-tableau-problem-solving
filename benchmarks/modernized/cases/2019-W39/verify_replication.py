from pathlib import Path
from zipfile import ZipFile
from lxml import etree

HERE = Path(__file__).resolve().parent


def c(r):
    assert {"Scatter:Sales", "Top 20 Bars", "Legend"} <= {
        x.get("name") for x in r.xpath("./worksheets/worksheet")
    }
    f = {
        x.get("caption"): x.find("calculation").get("formula")
        for x in r.xpath(".//column[calculation]")
    }
    assert "TOTAL" in f["Market Share"] and "Question Mark" in f["BCG Quadrant"]
    assert not any((caption or "").endswith(" Constant") for caption in f)
    for sheet, growth in (("Scatter:Orders", 0.25), ("Scatter:Sales", 0.30)):
        ws = r.find(f"./worksheets/worksheet[@name='{sheet}']")
        cuts = {
            ws.findtext("./table/cols"): 0.07,
            ws.findtext("./table/rows"): growth,
        }
        lines = ws.findall(".//reference-line")
        assert len(lines) == 2
        for line in lines:
            axis = line.get("axis-column")
            assert line.get("formula") == "constant" and line.get("scope") == "per-pane"
            assert axis == line.get("value-column") and line.get("label-type") == "none"
            assert float(line.get("value")) == cuts.pop(axis)
        assert not cuts


def main():
    c(
        etree.parse(
            str(
                HERE
                / f"outputs/{HERE.name}-replicated-workbook.twb"
            )
        ).getroot()
    )
    with ZipFile(
        HERE
        / "outputs/replicated-workbook.twbx"
    ) as z:
        assert any(x.endswith(".hyper") for x in z.namelist())
        c(etree.fromstring(z.read(next(x for x in z.namelist() if x.endswith(".twb")))))
    print("PASS: WW39 growth-share matrix")


if __name__ == "__main__":
    main()
