"""Tracker sheet. Local .xlsx backend now; Google Sheets backend is added by /connect."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from jobsys import ROOT, load_config

COLUMNS = [
    "ID", "Company", "Role", "Location", "Work mode", "CTC (if stated)", "Source", "Official apply link",
    "Posted date", "Closing date", "Match %", "Matched skills", "Missing skills", "Freshness",
    "Priority score", "Tier", "Referral score", "Contacts", "Application status", "Outreach status",
    "Referral received", "Last action", "Next action date", "Notes",
]
REJECTED_COLUMNS = ["ID", "Company", "Role", "Location", "Source", "Official apply link", "Posted date", "Reason"]
# Columns the user (or /apply, /followups) owns: a re-run of /search never blanks them.
USER_COLUMNS = {"Application status", "Outreach status", "Referral received", "Last action", "Next action date", "Notes", "Contacts"}


def _contacts_cell(contacts: list[dict]) -> str:
    return "; ".join(f"{c.get('name', 'unknown')} ({c.get('role', 'unknown')}) {c.get('link', '')} [{c.get('email_status', 'none')}]".strip()
                     for c in contacts)


def job_to_row(j: dict) -> dict:
    return {
        "ID": j.get("id"), "Company": j.get("company"), "Role": j.get("role"), "Location": j.get("location") or "unknown",
        "Work mode": j.get("work_mode") or "unknown", "CTC (if stated)": j.get("ctc") or "unknown",
        "Source": ", ".join(j.get("sources") or [j.get("source", "")]), "Official apply link": j.get("apply_url"),
        "Posted date": j.get("posted_date") or "unknown", "Closing date": j.get("closing_date") or "unknown",
        "Match %": "unknown" if j.get("match") is None else j.get("match"),
        "Matched skills": ", ".join(j.get("matched_skills", [])), "Missing skills": ", ".join(j.get("missing_skills", [])),
        "Freshness": j.get("freshness"), "Priority score": "review" if j.get("priority") is None else j.get("priority"),
        "Tier": j.get("tier"), "Referral score": j.get("referral", 0), "Contacts": _contacts_cell(j.get("contacts", [])),
        "Application status": j.get("application_status", "Not applied"), "Outreach status": j.get("outreach_status", "None"),
        "Referral received": j.get("referral_received", "No"), "Last action": j.get("last_action", "found"),
        "Next action date": j.get("next_action_date", ""),
        "Notes": "; ".join(j.get("flags", []) + ([j["notes"]] if j.get("notes") else [])),
    }


class XlsxTracker:
    def __init__(self, path: Path | None = None):
        cfg = load_config()
        self.path = Path(path or ROOT / cfg["tracker"]["xlsx_path"])

    def _open(self):
        if self.path.exists():
            return load_workbook(self.path)
        wb = Workbook()
        ws = wb.active
        ws.title = "Jobs"
        for name, cols in (("Jobs", COLUMNS), ("Rejected", REJECTED_COLUMNS)):
            sh = ws if name == "Jobs" else wb.create_sheet(name)
            sh.append(cols)
            for i, _ in enumerate(cols, 1):
                sh.cell(1, i).font = Font(bold=True, color="FFFFFF")
                sh.cell(1, i).fill = PatternFill("solid", fgColor="305496")
                sh.column_dimensions[get_column_letter(i)].width = 18
            sh.freeze_panes = "B2"
        return wb

    @staticmethod
    def _rows(sh) -> tuple[list[str], dict[str, int]]:
        header = [c.value for c in sh[1]]
        idx = {}
        for r in range(2, sh.max_row + 1):
            v = sh.cell(r, 1).value
            if v:
                idx[str(v)] = r
        return header, idx

    def upsert_jobs(self, jobs: list[dict]) -> int:
        wb = self._open()
        sh = wb["Jobs"]
        header, idx = self._rows(sh)
        for j in jobs:
            row = job_to_row(j)
            r = idx.get(row["ID"])
            if r is None:
                sh.append([row.get(h, "") for h in header])
                idx[row["ID"]] = sh.max_row
                continue
            for ci, h in enumerate(header, 1):
                existing = sh.cell(r, ci).value
                if h in USER_COLUMNS and existing not in (None, ""):
                    continue  # never overwrite progress the user/apply/followups recorded
                sh.cell(r, ci).value = row.get(h, "")
        self._save(wb)
        return len(jobs)

    def add_rejected(self, jobs: list[dict]) -> int:
        wb = self._open()
        sh = wb["Rejected"]
        header, idx = self._rows(sh)
        n = 0
        for j in jobs:
            if j.get("id") in idx:
                continue
            row = {"ID": j.get("id"), "Company": j.get("company"), "Role": j.get("role"), "Location": j.get("location"),
                   "Source": ", ".join(j.get("sources") or [j.get("source", "")]),
                   "Official apply link": j.get("apply_url"), "Posted date": j.get("posted_date") or "unknown",
                   "Reason": j.get("reject_reason", "unknown")}
            sh.append([row.get(h, "") for h in header])
            n += 1
        self._save(wb)
        return n

    def update_fields(self, job_id: str, fields: dict) -> None:
        wb = self._open()
        sh = wb["Jobs"]
        header, idx = self._rows(sh)
        if job_id not in idx:
            raise KeyError(f"job {job_id} not in tracker")
        for k, v in fields.items():
            if k not in header:
                raise KeyError(f"unknown column {k!r}")
            sh.cell(idx[job_id], header.index(k) + 1).value = v
        self._save(wb)

    def read_jobs(self) -> list[dict]:
        if not self.path.exists():
            return []
        sh = load_workbook(self.path, read_only=True)["Jobs"]
        rows = list(sh.iter_rows(values_only=True))
        return [dict(zip(rows[0], r)) for r in rows[1:] if r and r[0]]

    def _save(self, wb):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            wb.save(self.path)
        except PermissionError as e:
            raise PermissionError(f"{self.path} is open in another program (Excel?) - close it and retry") from e


def get_tracker():
    backend = load_config()["tracker"]["backend"]
    if backend == "xlsx":
        return XlsxTracker()
    raise NotImplementedError(f"tracker backend {backend!r} is set up by /connect")
