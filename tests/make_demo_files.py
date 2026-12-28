"""Make the demo plant's Word and Excel files (release 5.317, the design workspace's ``docs/mods/demo-sandbox-plan.md``,
decision 1542): every ``.docx`` and ``.xlsx`` in ``docrepo/sample/demo/plant/files``. All of it is made up.

Run by hand, never by DocRepo or its tests, after changing what a file says:

    .venv\\Scripts\\python.exe tests\\make_demo_files.py

Each file's author and last-modified-by are "DocRepo sample", and nobody else is named in its properties. openpyxl writes the
day an Excel file was made as its modified date, so a run changes those files even when their words stay the same.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FILES = Path(__file__).resolve().parent.parent / "docrepo" / "sample" / "demo" / "plant" / "files"
WHO = "DocRepo sample"
WHEN = datetime(2026, 12, 1, 8, 0)


def word(path: str, title: str, parts: list) -> None:
    """A Word file: its title, then each part: a string is a paragraph, ("h", words) a heading, ("l", lines) bullets,
    ("n", lines) numbered steps, ("t", rows) a table whose first row is its header."""
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(title, level=0)
    for part in parts:
        if isinstance(part, str):
            doc.add_paragraph(part)
            continue
        kind, body = part
        if kind == "h":
            doc.add_heading(body, level=1)
        elif kind == "t":
            table = doc.add_table(rows=len(body), cols=len(body[0]))
            table.style = "Light Grid Accent 1"
            for r, row in enumerate(body):
                for c, cell in enumerate(row):
                    table.cell(r, c).text = cell
        else:
            for line in body:
                doc.add_paragraph(line, style="List Bullet" if kind == "l" else "List Number")
    p = doc.core_properties
    p.author = p.last_modified_by = WHO
    p.title = p.subject = p.keywords = p.comments = p.category = ""
    p.created = p.modified = WHEN
    p.revision = 1
    doc.save(FILES / path)


def sheet(ws, rows: list[list], widths: list[int], header: int = 1) -> None:
    """Rows on a sheet, the header row bold on a pale ground, columns as wide as given."""
    for row in rows:
        ws.append(row)
    for cell in ws[header]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DCE6F1")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(header + 1, 1)


def excel(path: str, wb: Workbook) -> None:
    wb.properties.creator = wb.properties.lastModifiedBy = WHO
    wb.properties.created = wb.properties.modified = WHEN
    wb.save(FILES / path)


def shared() -> None:
    word("shared/C-301 datasheet rev B.docx", "C-301 recycle gas compressor: datasheet, revision B", [
        "The replacement machine. It takes the gas the reactor didn't use and sends it round again.",
        ("t", [["", "Old machine", "New machine"], ["Gas flow", "42,000 m3/h", "42,000 m3/h"], ["Inlet pressure", "18 barg", "18 barg"],
               ["Outlet pressure", "24 barg", "24 barg"], ["Motor", "1,100 kW", "900 kW"], ["Weight with base", "9 tonnes", "11 tonnes"],
               ["Shaft seal", "Oil", "Dry gas"]]),
        ("h", "What changes for us"),
        ("l", ["No oil system, so four pumps and a tank go away.", "Two tonnes heavier: check the crane and the foundation.",
               "Quieter: 82 dB at one metre, where the old one was 94."]),
        ("h", "Still open"),
        ("l", ["Pipe connections move by up to 150 mm. The vendor's drawing will show them.", "Whether the vibration sensors carry over."]),
    ])
    word("shared/E-214 exchanger datasheet.docx", "E-214 pellet water cooler: datasheet", [
        "Cools the water that carries the pellets away from the cutter. Pellet water runs through the tubes, cooling water around them.",
        ("t", [["", "Pellet water (tubes)", "Cooling water (shell)"], ["Flow", "180 m3/h", "240 m3/h"], ["Temperature in", "62 °C", "24 °C"],
               ["Temperature out", "50 °C", "33 °C"], ["Highest allowed", "80 °C", "50 °C"], ["Material", "Stainless steel", "Carbon steel"]]),
        ("h", "Good to know"),
        ("l", ["212 tubes, 4.9 m long.", "Cooling water comes from P-204A through V-110.",
               "A dirty cooler shows as a rising outlet temperature at the same flow. The outlet transmitter is the only one, so check it before trusting it.",
               "Clean once a year. It takes one shift."]),
    ])
    wb = Workbook()
    ws = wb.active
    ws.title = "Weekly fines"
    weekly = [0.38, 0.41, 0.36, 0.44, 0.40, 0.39, 0.43, 0.37, 0.41, 0.45, 0.42, 0.42]
    notes = {4: "Customer complaint", 7: "Blocked die", 10: "Customer complaint; knives at day 10", 12: "Last week before the water trial"}
    sheet(ws, [["Week", "Fines wt%", "Limit wt%", "Samples", "Note"],
               *([i, v, 0.30, 7, notes.get(i, "")] for i, v in enumerate(weekly, 1))], [8, 12, 12, 10, 40])
    chart = LineChart()
    chart.title = "Line 2 fines against the limit"
    chart.y_axis.title, chart.x_axis.title = "wt%", "Week"
    chart.y_axis.delete = chart.x_axis.delete = False
    chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=1, max_row=13), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=13))
    ws.add_chart(chart, "G2")
    about = wb.create_sheet("About")
    sheet(about, [["What this is"], ["One number a week: the average of the lab's daily samples from Line 2."],
                  ["Fines are the dust that falls through a 500 micron sieve. The limit is 0.30 wt%."],
                  ["The lab adds a row every Monday. Mark a trial week as a trial."]], [90])
    excel("shared/Line 2 fines trend.xlsx", wb)
    wb = Workbook()
    ws = wb.active
    ws.title = "Scope"
    rows = [["No.", "Job", "Equipment", "Owner", "Hours", "Status"],
            [1, "Replace the recycle gas compressor", "C-301", "Me", 620, "On the list"],
            [2, "Check the compressor foundation", "C-301", "Priya Shah", None, "Hours missing"],
            [3, "Inspect the loop reactor", "R-201", "Priya Shah", 240, "On the list"],
            [4, "Test 11 relief valves", "PSV-212 and others", "Tom Becker", 90, "On the list"],
            [5, "Change the pump seal", "P-204A", "Tom Becker", 16, "On the list"],
            [6, "Replace the isolation valve's packing", "V-110", "Tom Becker", 8, "On the list"],
            [7, "Jet wash the pellet water cooler", "E-214", "Tom Becker", 24, "Proposed"],
            [8, "Replace the dryer's dust screen", "D-220", "Mike Ortiz", 12, "Proposed"],
            [9, "Service the extruder gearbox", "EX-201", "Tom Becker", 60, "On the list"],
            [10, "Clean the cooling water basin", "", "Mike Ortiz", 48, "On the list"],
            [11, "Paint the pipe rack over the road", "", "Rob Lee", 110, "Proposed"],
            [12, "Replace lights in the compressor house", "", "Rob Lee", 30, "On the list"],
            [13, "Repair the control room roof", "", "Rob Lee", 45, "On the list"],
            [14, "Calibrate the reactor's temperature probes", "R-201", "Tyler Nguyen", 36, "On the list"]]
    sheet(ws, rows, [6, 44, 20, 16, 9, 18])
    ws.append([])
    ws.append(["", "Total hours", "", "", sum(r[4] or 0 for r in rows[1:])])
    excel("shared/Turnaround 2027 scope list.xlsx", wb)


def saved() -> None:
    word("saved/HF-35 trial plan.docx", "HF-35 trial plan: three days on Line 2", [
        "HF-35 is a plastic that flows more easily than our usual grade. The customer wants it for thin-walled food tubs. The trial shows whether Line 2 can make it steadily, and gives them twenty bags to try.",
        ("h", "The three days"),
        ("t", [["Day", "What we run", "What we look for"], ["1", "Change over from the usual grade, then half rate", "Clean change, no lumps"],
               ["2", "Full rate", "Even pellets, steady melt pressure"], ["3", "Full rate, fill the sample bags", "Two samples in a row that pass"]]),
        ("h", "Samples"), ("l", ["Every four hours, day and night: melt flow, colour and fines.", "Keep half of each sample for the customer."]),
        ("h", "We stop if"),
        ("l", ["melt pressure on EX-201 goes over 180 bar;", "pellets stick together in the dryer;", "two samples in a row miss a melt flow of 33 to 37."]),
        "Off-spec pellets go to the empty silo and are sold as mixed grade.",
    ])
    word("saved/C-301 general arrangement notes rev B.docx", "C-301 general arrangement: notes to revision B", [
        "From Corvane Compressors, ahead of the full drawing package.",
        ("t", [["Item", "Value"], ["Overall size", "4.6 m long, 2.2 m wide, 2.4 m high"], ["Weight with base", "11 tonnes, lifted as one piece"],
               ["Lifting points", "4, on the base frame"], ["Anchor bolts", "8, size on the base drawing"], ["Space to pull the rotor", "2.8 m, on the motor side"]]),
        ("h", "Pipe connections"),
        ("l", ["Inlet: 16 inch, 120 mm lower than on the old machine.", "Outlet: 12 inch, in the same place.", "Seal gas: 1 inch, new."]),
        ("h", "Not in these notes"), ("l", ["The base drawing.", "The anchor bolt template: please don't drill from this document."]),
    ])
    word("saved/Extruder start-up checklist.docx", "EX-201 start-up checklist", [
        "For a start from cold. Allow four hours. One person at the panel, one at the die.",
        ("n", ["Check that the last crew's locks and tags are off.", "Turn on the barrel heaters. Wait until every zone is at 200 °C.",
               "Hold for 90 minutes, so the plastic in the middle melts too.", "Start the pellet water and check the flow on the panel.",
               "Check that the knives are sharp and note the set number.", "Turn the screw by hand. If it won't turn, wait another 30 minutes.",
               "Start the gearbox oil pump.", "Start the screw at 40 rpm.", "Watch the strands at the die: no bubbles, no black specks.",
               "Bring the cutter in and start the dryer.", "Go up 20 rpm at a time, five minutes between steps.",
               "Take the first sample to the lab, and write the time in the shift log."]),
        "Never stand in front of the die while it's heating.",
    ])
    wb = Workbook()
    ws = wb.active
    ws.title = "Conversions"
    sheet(ws, [["From", "To", "Multiply by", "For example"],
               *([a, b, f, f"10 {a} = {10 * f:,.4g} {b}"] for a, b, f in [
                   ("bar", "psi", 14.504), ("psi", "bar", 0.06895), ("kg", "lb", 2.2046), ("lb", "kg", 0.45359), ("tonne", "short ton", 1.1023),
                   ("m3/h", "US gpm", 4.4029), ("US gpm", "m3/h", 0.22712), ("kW", "hp", 1.341), ("inch", "mm", 25.4), ("wt%", "ppm by weight", 10000)])],
          [12, 16, 14, 34])
    ws.append([])
    ws.append(["Temperature needs two steps: °F = °C x 1.8 + 32"])
    excel("saved/Unit conversion sheet.xlsx", wb)


def downloads() -> None:
    word("downloads/Acids and alkalis training notes.docx", "Acids and alkalis: training notes", [
        "Half an hour for anyone who opens a drum, a line or a sample bottle in the water treatment area.",
        ("h", "The short version"),
        ("t", [["", "Acid", "Alkali (caustic)"], ["pH", "Below 7", "Above 7"], ["Where we use it", "Cooling water dosing", "Neutralising the drain"],
               ["On skin", "Stings at once", "Feels soapy, and hurts later"], ["First thing to do", "Rinse for 15 minutes", "Rinse for 15 minutes"]]),
        ("h", "Rules"),
        ("l", ["Add acid to water, never water to acid. It heats up and spits.", "Face shield, long gloves and an apron, even for a small job.",
               "Know where the safety shower is before you start, and check that it runs.", "Never store the two side by side."]),
        ("h", "Check yourself"),
        ("n", ["Your glove feels slippery. What might that mean?", "Which one can burn you without hurting at first?"]),
    ])
    word("downloads/HF-35 customer spec sheet.docx", "HF-35: what the customer asked for", [
        "From Alder Packaging, for thin-walled food tubs.",
        ("t", [["Property", "Asked for", "Our usual grade"], ["Melt flow, g in 10 minutes", "33 to 37", "12"], ["Fines, wt%", "0.20 or less", "0.30 or less"],
               ["Colour", "Clear, no yellow", "Clear"], ["Drop test at 5 °C", "No cracks from 1.2 m", "No cracks from 1.5 m"]]),
        ("h", "The sample"), ("l", ["Twenty bags of 25 kg.", "The lab's results in the box.", "A label on each bag with the date and the time it was filled."]),
        "Their machine makes 9,000 tubs an hour, so one bad bag shows up quickly.",
    ])


if __name__ == "__main__":
    shared()
    saved()
    downloads()
    for f in sorted(FILES.rglob("*.*")):
        print(f"{f.stat().st_size:>8,}  {f.relative_to(FILES)}")
