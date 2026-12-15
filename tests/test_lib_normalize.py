"""Tests for cfx lib normalize (copperfox.lib.normalize): replaces NormalizeLibParams.pas.

The synthetic tests build their SchLib with cfx lib create-parts. Sheets (SchDoc) and the
comparison with Altium need CFX_TESTDATA inside Dropbox: the template's normalize_libs.py keeps
every file it hands to Altium in Libraries/History/Stueckliste_<date>/, so the backup of one run
is Altium's result of the run before (research/m1a.md).
"""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile
from altium_monkey.altium_record_sch__designator import AltiumSchDesignator
from altium_monkey.altium_record_sch__pin import AltiumSchPin
from altium_monkey.altium_sch_enums import PinElectrical

from copperfox import guard
from copperfox.cli import main
from copperfox.io.handoff import dropbox_root_of
from copperfox.lib.normalize import designator_text, first_shown, natural_key

logging.disable(logging.WARNING)

TESTDATA = os.environ.get("CFX_TESTDATA")


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def write_job(path: Path, text: str) -> None:
    path.write_bytes(text.replace("\n", "\r\n").encode("cp1252"))


UID = re.compile(rb"(UniqueID|UNIQUEID)=[A-Z]{8}")


def records(path: Path) -> dict[str, list[bytes]]:
    """Every stream of an Altium file as its records, UniqueID values masked."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as tmp:
            member = next(
                n for n in archive.namelist() if n.lower().endswith((".schdoc", ".schlib"))
            )
            target = Path(tmp) / Path(member).name
            target.write_bytes(archive.read(member))
            return records(target)
    ole = AltiumOleFile(str(path))
    out = {}
    try:
        for entry in ole.listdir():
            name = "/".join(entry)
            data = ole.openstream(entry)
            items, offset = [], 0
            while offset + 4 <= len(data):
                size = int.from_bytes(data[offset : offset + 3], "little")
                items.append(UID.sub(rb"\1=X", data[offset + 4 : offset + 4 + size]))
                offset += 4 + size
            out[name] = items
    finally:
        ole.close()
    return out


SCH_LIB = """\
LIB|SCH|{folder}\\Part.SchLib
SYM|PART1|U|Part one|test symbol|1
PARAM|Manufacturer|ACME
PARAM|Datasheet|https://example.com/part1.pdf
MODEL|FP1
RECT|1|0|-30|40|0
PIN|1|1|IN|0|-10|2|0|20|1|1
PIN|1|2|OUT|40|-20|0|1|20|0|1
SYMEND
SYM|AAA|R|First|first symbol in the list|1
PARAM|Vendor|Old
RECT|1|0|-30|40|0
PIN|1|1|A|0|-10|2|0|20|1|1
SYMEND
LIBEND
END
"""


class NaturalOrderTest(unittest.TestCase):
    def test_altium_list_order(self) -> None:
        names = ["18650", "74LVC1G79", "24AA02", "24AA0x", "Capacitor_1", "capacitor"]
        self.assertEqual(
            sorted(names, key=natural_key),
            ["24AA0x", "24AA02", "74LVC1G79", "18650", "capacitor", "Capacitor_1"],
        )


class NormalizeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        parts = self.folder / "parts_job.txt"
        write_job(parts, SCH_LIB.format(folder=self.folder))
        code, out, err = run_cfx("lib", "create-parts", str(parts))
        self.assertEqual(code, 0, out + err)
        self.lib = self.folder / "Part.SchLib"
        lib = am.AltiumSchLib(self.lib)  # give PART1 a vault binding as Altium's content has
        record = lib.symbols[0].component_record
        record.update({"VaultGUID": "V-1", "ItemGUID": "I-1", "RevisionGUID": "R-1"})
        record["SourceLibraryName"] = "Vault.SchLib"
        lib.save(self.lib)
        self.job = self.folder / "libparams_job.txt"

    def run_job(self, text: str, *extra: str) -> tuple[int, str, str]:
        write_job(self.job, text.format(lib=self.lib, folder=self.folder))
        return run_cfx("lib", "normalize", str(self.job), *extra)

    def log(self) -> str:
        return self.job.with_suffix(".log").read_text(encoding="utf-8")

    def symbol(self, name: str):
        lib = am.AltiumSchLib(self.lib)
        return next(s for s in lib.symbols if (s.original_name or s.name) == name)

    def test_all_commands(self) -> None:
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|part1\nSET|manufacturer|Texas Instruments\n"
            "SET|Supplier 1|*\nSET|Supplier Part Number 1|123\nDEL|Datasheet\nFPLOCAL\n"
            "CMPLOCAL|Part.SchLib\nPINTYPE|2|Power\nCOMPEND\n"
            "COMP|AAA\nDEL|Vendor\nSET|Manufacturer|*\nCMPLOCAL|\nCOMPEND\nLIBEND\nEND\n"
        )
        self.assertEqual(code, 0, out + err)
        log = self.log()
        self.assertIn("    set manufacturer = Texas Instruments", log)
        self.assertIn("    new Supplier 1 = *", log)
        self.assertIn("    removed Datasheet", log)
        self.assertIn("    footprint local FP1", log)
        self.assertIn("    component local, source Part.SchLib", log)
        self.assertIn("    pin 2 type = Power", log)
        # PART1: SET x3, DEL, FPLOCAL (1 model), CMPLOCAL, PINTYPE; AAA: DEL, SET, CMPLOCAL
        self.assertIn("  saved (10 changes)", log)
        self.assertIn("Done: 1 libraries and 0 sheets saved, 0 unchanged, 0 errors.", log)

        part = self.symbol("PART1")
        params = [p for p in part.parameters if type(p).__name__ == "AltiumSchParameter"]
        names = [p.name for p in params]
        self.assertNotIn("Datasheet", names)
        manufacturer = next(p for p in params if p.name.lower() == "manufacturer")
        self.assertEqual(
            (manufacturer.name, manufacturer.text), ("manufacturer", "Texas Instruments")
        )
        new = next(p for p in params if p.name == "Supplier 1")
        self.assertTrue(new.is_hidden)
        self.assertEqual(new.owner_part_id, -1)
        record = part.component_record
        self.assertFalse({"VaultGUID", "ItemGUID", "RevisionGUID"} & set(record))
        self.assertEqual(record["SourceLibraryName"], "Part.SchLib")
        models = [i for i in part.implementations if i.model_type == "PCBLIB"]
        self.assertEqual([(m.model_name, m.is_current) for m in models], [("FP1", True)])
        raw = models[0].serialize_to_record()
        self.assertFalse(any(k.lower().startswith(("datafile", "modeldatafile")) for k in raw))
        pin2 = next(p for p in part.pins if p.designator == "2")
        self.assertEqual(pin2.electrical, PinElectrical.POWER)

        aaa = self.symbol("AAA")
        self.assertEqual(aaa.component_record["SourceLibraryName"], "*")

    def test_new_parameters_go_where_altium_puts_them(self) -> None:
        self.assertEqual(first_shown(am.AltiumSchLib(self.lib)), "AAA")
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|AAA\nSET|N1|1\nSET|N2|2\nCOMPEND\n"
            "COMP|PART1\nSET|N1|1\nSET|N2|2\nCOMPEND\nLIBEND\n"
        )
        self.assertEqual(code, 0, out + err)

        def order(name: str) -> list[str]:
            symbol = self.symbol(name)
            top = [o for o in symbol._objects if getattr(o, "parent", None) is None]
            return [getattr(o, "name", None) or type(o).__name__ for o in top]

        # the symbol the editor shows on opening: after the last ordinary parameter
        aaa = order("AAA")
        self.assertEqual(aaa[aaa.index("Vendor") + 1 : aaa.index("Vendor") + 3], ["N1", "N2"])
        # any other symbol: at the end, before Designator and Comment
        part = order("PART1")
        self.assertEqual(
            part[part.index("Designator") - 2 : part.index("Designator")], ["N1", "N2"]
        )

    def test_no_change_leaves_the_file(self) -> None:
        before = self.lib.read_bytes()
        code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nCOMPEND\nLIBEND\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("  no change", self.log())
        self.assertIn("0 libraries and 0 sheets saved, 1 unchanged", self.log())
        self.assertEqual(self.lib.read_bytes(), before)

    def test_unchanged_set_counts_as_a_change(self) -> None:
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|Manufacturer|ACME\nCOMPEND\nLIBEND\n"
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("  saved (1 changes)", self.log())  # as the script counted

    def test_errors_are_lines(self) -> None:
        before = self.lib.read_bytes()
        code, out, err = self.run_job(
            "SET|A|1\nBOGUS|x\nLIB|{folder}\\missing.SchLib\nCOMP|X\nSET|A|1\nLIBEND\n"
            "LIB|{folder}\\Part.txt\nLIBEND\n"
            "LIB|{lib}\nDES|U1\nCOMP|NOPE\nSET|A|1\nCOMPEND\nCOMP|PART1\nPINTYPE|9|Power\n"
            "PINTYPE|1|Sideways\nSET|A|1|2\nCOMPEND\nLIBEND\n"
        )
        self.assertEqual(code, 1, out + err)
        log = self.log()
        self.assertIn("ERROR SET outside a LIB or SHEET block: SET|A|1", log)
        self.assertIn("ERROR unknown line: BOGUS|x", log)
        self.assertIn("ERROR file missing:", log)
        self.assertIn("ERROR LIB needs a .SchLib:", log)
        self.assertIn("ERROR DES outside a SHEET block: DES|U1", log)
        self.assertIn("  ERROR component missing: NOPE", log)
        self.assertIn("    ERROR pin missing: 9", log)
        self.assertIn("    ERROR unknown pin type: Sideways", log)
        self.assertIn("ERROR SET value must not contain '|': SET|A|1|2", log)
        self.assertEqual(log.count("ERROR"), 9, log)  # lines after a failed LIB/COMP stay quiet
        self.assertEqual(self.lib.read_bytes(), before)  # nothing changed, nothing saved

    def test_unfinished_and_mismatched_blocks_are_not_saved(self) -> None:
        before = self.lib.read_bytes()
        code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nSHEETEND\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("ERROR SHEETEND closes a LIB block, not saved", self.log())
        code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\n")
        self.assertEqual(code, 1, out + err)
        self.assertIn("ERROR job ended without LIBEND, not saved", self.log())
        self.assertEqual(self.lib.read_bytes(), before)

    def test_same_library_in_two_blocks(self) -> None:
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n"
            "LIB|{lib}\nCOMP|PART1\nSET|B|2\nCOMPEND\nLIBEND\n"
        )
        self.assertEqual(code, 0, out + err)
        names = {p.name for p in self.symbol("PART1").parameters}
        self.assertTrue({"A", "B"} <= names)
        self.assertIn("Done: 1 libraries and 0 sheets saved", self.log())

    def test_backup_before_writing(self) -> None:
        code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n")
        self.assertEqual(code, 0, out + err)
        backups = list(self.folder.glob(".cfx/History/*/Part.SchLib"))
        self.assertEqual(len(backups), 1)

    def test_out_lib_root_and_altium(self) -> None:
        before = self.lib.read_bytes()
        out_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out_dir, True)
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n", "--out", str(out_dir)
        )
        self.assertEqual(code, 0, out + err)
        self.assertTrue((out_dir / "Part.SchLib").is_file())
        self.assertTrue((out_dir / "libparams_job.log").is_file())
        self.assertEqual(self.lib.read_bytes(), before)

        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere, True)
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n", "--lib-root", str(elsewhere)
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn("outside the library folder", err)

        with mock.patch.object(guard, "altium_running", return_value=True):
            code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n")
        self.assertEqual(code, 3, out + err)
        self.assertEqual(self.lib.read_bytes(), before)

    def test_relative_out_beside_the_job_folder(self) -> None:
        """--out ..\\copy from inside the job folder is a sibling, not the source folder."""
        sibling = self.folder.parent / (self.folder.name + "-copy")
        self.addCleanup(shutil.rmtree, sibling, True)
        cwd = os.getcwd()
        os.chdir(self.folder)
        self.addCleanup(os.chdir, cwd)
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n", "--out", f"..\\{sibling.name}"
        )
        self.assertEqual(code, 0, out + err)
        self.assertTrue((sibling / "Part.SchLib").is_file())
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n", "--out", "sub"
        )
        self.assertEqual(code, 2, out + err)  # inside the job folder: still refused

    def test_out_into_the_folder_of_an_unchanged_library_is_refused(self) -> None:
        """Every file the job names is a source, also one with no change: --out into its folder
        would let a changed library of the same name from elsewhere replace it."""
        other = self.folder / "other"
        other.mkdir()
        shutil.copy2(self.lib, other / "Part.SchLib")
        before = self.lib.read_bytes()
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|PART1\nCOMPEND\nLIBEND\n"
            "LIB|{folder}\\other\\Part.SchLib\nCOMP|PART1\nSET|B|2\nCOMPEND\nLIBEND\n",
            "--out",
            str(self.folder),
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn("inside the source folder", err)
        self.assertEqual(self.lib.read_bytes(), before)

    def test_refused_run_does_not_report_saved_files(self) -> None:
        """The log reaches the console only once the files are written."""
        with mock.patch.object(guard, "altium_running", return_value=True):
            code, out, err = self.run_job("LIB|{lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n")
        self.assertEqual(code, 3, err)
        self.assertNotIn("saved", out)
        self.assertFalse(self.job.with_suffix(".log").exists())

    def test_case_folds_only_a_to_z(self) -> None:
        """As the script's UpperCase: "MASSE" does not match "Maße", "manufacturer" does
        match "Manufacturer"."""
        code, out, err = self.run_job(
            "LIB|{lib}\nCOMP|part1\nSET|Maße|1\nSET|MASSE|2\nSET|manufacturer|X\nCOMPEND\nLIBEND\n"
        )
        self.assertEqual(code, 0, out + err)
        names = {
            p.name: p.text
            for p in self.symbol("PART1").parameters
            if type(p) is am.AltiumSchParameter
        }
        self.assertEqual((names.get("Maße"), names.get("MASSE")), ("1", "2"))
        self.assertEqual(names.get("manufacturer"), "X")
        self.assertNotIn("Manufacturer", names)

    def test_job_named_log_is_refused(self) -> None:
        """The log goes next to the job as <job>.log: a job named *.log would be replaced."""
        job = self.folder / "libparams_job.log"
        write_job(job, f"LIB|{self.lib}\nCOMP|PART1\nSET|A|1\nCOMPEND\nLIBEND\n")
        before, lib_before = job.read_bytes(), self.lib.read_bytes()
        code, out, err = run_cfx("lib", "normalize", str(job))
        self.assertEqual(code, 2, out + err)
        self.assertIn("would replace the input itself", err)
        self.assertEqual(job.read_bytes(), before)
        self.assertEqual(self.lib.read_bytes(), lib_before)

    def test_console_that_cannot_show_a_character(self) -> None:
        """A cp1252 console (pipe) gets an escape, the run and its log go on."""
        folder = self.folder / "\u03a9-libs"
        folder.mkdir()
        lib = folder / "Part.SchLib"
        shutil.copy2(self.lib, lib)
        self.job.write_bytes(
            f"LIB|{lib}\r\nCOMP|PART1\r\nSET|A|1\r\nCOMPEND\r\nLIBEND\r\n".encode()
        )
        console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with redirect_stdout(console), redirect_stderr(io.StringIO()):
            code = main(["lib", "normalize", str(self.job)])
        self.assertEqual(code, 0)
        self.assertIn("\u03a9-libs", self.log())
        self.assertIn("saved (1 changes)", self.log())


def history_folder() -> Path | None:
    root = dropbox_root_of(Path(TESTDATA)) if TESTDATA else None
    folder = root / "_Entwicklung" / "Elektronik" / "Libraries" / "History" if root else None
    return folder if folder and (folder / "Stueckliste_2026-12-03_0925").is_dir() else None


@unittest.skipUnless(history_folder(), "needs CFX_TESTDATA inside Dropbox with Libraries/History")
class AltiumNormalizeTest(unittest.TestCase):
    """Jobs of the template run again on copies of their backups, against Altium's result."""

    def run_backup(self, name: str, keep, after) -> None:
        source = history_folder() / name
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            lines, files, kept = [], {}, False
            for line in (
                source.joinpath("libparams_job.txt").read_bytes().decode("cp1252").splitlines()
            ):
                command, _, rest = line.partition("|")
                if command in ("LIB", "SHEET"):
                    path = rest.split("|")[0]
                    kept = keep(path)
                    if kept:
                        rel = self.backup_path(path)
                        copy = folder / "files" / rel
                        copy.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source / rel, copy)
                        files[copy] = after(rel)
                        line = f"{command}|{copy}"
                if kept or command == "END":
                    lines.append(line)
            job = folder / "libparams_job.txt"
            write_job(job, "\n".join(lines) + "\n")
            with mock.patch.object(guard, "altium_running", return_value=False):
                code, out, err = run_cfx("lib", "normalize", str(job))
            self.assertEqual(code, 0, out + err)
            self.assertTrue(files)
            for ours, theirs in files.items():
                with self.subTest(file=ours.name):
                    self.assertEqual(records(ours), records(theirs))

    @staticmethod
    def backup_path(path: str) -> Path:
        """Where normalize_libs.py put the file in the backup folder."""
        parts = Path(path.replace("\\", "/")).parts
        lower = [p.lower() for p in parts]
        if "libraries" in lower:
            return Path(*parts[lower.index("libraries") + 1 :])
        return Path("Blaetter", parts[-2], parts[-1])

    def test_sheets_des_set(self) -> None:
        """03.12.2026 09:25: DES/SET on three DA08_CPU sheets; result = backup of 09:33."""
        nxt = history_folder() / "Stueckliste_2026-12-03_0933"
        self.run_backup(
            "Stueckliste_2026-12-03_0925",
            lambda p: p.lower().endswith(("bedienung.schdoc", "debug.schdoc")),
            lambda rel: nxt / rel,
        )

    def test_sheet_inst(self) -> None:
        """03.12.2026 09:07: INST (CMPLOCAL + FPLOCAL) on Bedienung; result = Altium's zip."""
        project = Path(TESTDATA) / "DA08_CPU" / "History"
        zips = sorted(project.glob("Bedienung.~(1).SchDoc.Zip"))
        if not zips:
            self.skipTest("Altium's local history of Bedienung.SchDoc is missing")
        self.run_backup("Stueckliste_2026-12-03_0907", lambda p: True, lambda rel: zips[0])

    def sheet_copy(self, folder: Path) -> Path:
        source = history_folder() / "Stueckliste_2026-12-03_0925" / "Blaetter"
        sheet = next(source.glob("*/Controller.SchDoc"))
        copy = folder / "Controller.SchDoc"
        shutil.copy2(sheet, copy)
        return copy

    @staticmethod
    def part(path: Path, designator: str):
        doc = am.AltiumSchDoc(path)
        return next(c for c in doc.components if designator_text(c) == designator)

    def assert_numbered_by_position(self, component) -> None:
        """Altium numbers a placed part's objects by their position (pins and -1 aside)."""
        for k, o in enumerate(component.children):
            if isinstance(o, AltiumSchPin) or o.index_in_sheet == -1:
                continue
            if type(o).__name__ == "AltiumSchImplementationList":
                continue
            self.assertEqual(o.index_in_sheet or 0, k, type(o).__name__)

    def test_new_sheet_parameters_with_any_name(self) -> None:
        """SET of Description or Designator on a placed part adds a hidden parameter of that
        name, like the script; the part's description and designator stay as they were."""
        with tempfile.TemporaryDirectory() as tmp:
            sheet = self.sheet_copy(Path(tmp))
            before = self.part(sheet, "R200")
            description = before.component_description
            job = Path(tmp) / "libparams_job.txt"
            write_job(
                job,
                f"SHEET|{sheet}\nDES|R200\nSET|Description|Probe text\nSET|Designator|R999\n"
                "SET|Manufacturer|Yageo\nCOMPEND\nSHEETEND\nEND\n",
            )
            with mock.patch.object(guard, "altium_running", return_value=False):
                code, out, err = run_cfx("lib", "normalize", str(job))
            self.assertEqual(code, 0, out + err)
            after = self.part(sheet, "R200")
            self.assertEqual(after.component_description, description)
            params = {p.name: p for p in after.parameters if type(p) is am.AltiumSchParameter}
            self.assertEqual(params["Description"].text, "Probe text")
            self.assertEqual(params["Designator"].text, "R999")
            self.assertTrue(params["Description"].is_hidden)
            self.assertEqual(params["Manufacturer"].text, "Yageo")
            self.assert_numbered_by_position(after)

    def test_new_sheet_parameter_on_a_part_without_parameters(self) -> None:
        """No ordinary parameter yet: the new ones go before Designator, Comment and models,
        numbered by position; the objects behind them move up by one."""
        with tempfile.TemporaryDirectory() as tmp:
            sheet = self.sheet_copy(Path(tmp))
            doc = am.AltiumSchDoc(sheet)
            r200 = next(c for c in doc.components if designator_text(c) == "R200")
            for p in [
                p
                for p in r200.children
                if type(p) is am.AltiumSchParameter and (p.name or "").casefold() != "comment"
            ]:
                doc.remove_object(p)
            doc.save(sheet)
            before = [o.index_in_sheet for o in self.part(sheet, "R200").children]
            job = Path(tmp) / "libparams_job.txt"
            write_job(
                job,
                f"SHEET|{sheet}\nDES|R200\nSET|Manufacturer|Yageo\nSET|Supplier 1|Mouser\n"
                "COMPEND\nSHEETEND\nEND\n",
            )
            with mock.patch.object(guard, "altium_running", return_value=False):
                code, out, err = run_cfx("lib", "normalize", str(job))
            self.assertEqual(code, 0, out + err)
            children = self.part(sheet, "R200").children
            names = [getattr(o, "name", "") for o in children]
            at = names.index("Manufacturer")
            self.assertEqual(names[at + 1], "Supplier 1")
            self.assertIsInstance(children[at + 2], AltiumSchDesignator)
            self.assertEqual([o.index_in_sheet for o in children[at : at + 2]], [at, at + 1])
            moved = [o.index_in_sheet for o in children[at + 2 :]]
            self.assertEqual(moved, [v + 2 if (v or 0) > 0 else v for v in before[at:]])
            self.assertEqual([o.index_in_sheet for o in children[:at]], before[:at])

    def test_index_in_sheet_of_a_record_that_had_none(self) -> None:
        """02.12.2026 23:34: new parameters at the front of ISO6762DWR's shown symbol give its
        first rectangle an IndexInSheet; Altium writes it after IsNotAccesible (backup 00:50)."""
        nxt = history_folder() / "Stueckliste_2026-12-03_0050"
        self.run_backup(
            "Stueckliste_2026-12-02_2334",
            lambda p: p.lower().endswith("iso6762dwr.schlib"),
            lambda rel: nxt / rel,
        )

    def test_libraries(self) -> None:
        """03.12.2026 00:50: SET/DEL/FPLOCAL/CMPLOCAL on SchLibs; result = backup of 08:22."""
        nxt = history_folder() / "Stueckliste_2026-12-03_0822"
        names = (
            "bat54c-7-f.schlib",
            "iso7762fdbqr.schlib",
            "cp2104-f03-gm.schlib",
            "2n7002.schlib",
        )
        self.run_backup(
            "Stueckliste_2026-12-03_0050",
            lambda p: p.lower().endswith(names),
            lambda rel: nxt / rel,
        )


if __name__ == "__main__":
    unittest.main()
