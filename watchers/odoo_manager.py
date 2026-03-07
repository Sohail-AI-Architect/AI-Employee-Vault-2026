"""
Odoo Manager — Gold Tier AI Employee
JSON-RPC connection to Odoo 19 Community for automated invoicing
and accounting audits.

Watches: Needs_Action/Odoo/TASK_odoo_*.md every 30s
Results: Done/ODOO_RESULT_*.md
Log:     Logs/odoo_log.md

Skills:
  - create_invoice: Create customer invoices or vendor bills
  - account_balance: Query account balances (date range)
  - financial_report: Trial balance, P&L, balance sheet
  - journal_entry: Post journal entries with debit/credit lines
"""
import json
import time
import re
import logging
from pathlib import Path
from datetime import datetime, date

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s [ODOO] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action" / "Odoo"
DONE = VAULT / "Done"
LOGS_DIR = VAULT / "Logs"
DASHBOARD = VAULT / "Dashboard.md"
CONFIG_FILE = VAULT / "odoo_config.json"
ODOO_LOG = LOGS_DIR / "odoo_log.md"

INTERVAL = 30


# ══════════════════════════════════════════════════════════════════
#  JSON-RPC TRANSPORT
# ══════════════════════════════════════════════════════════════════

class OdooRPC:
    """Lightweight JSON-RPC client for Odoo 19 Community."""

    def __init__(self, url, db, username, password):
        self.url = url.rstrip("/")
        self.db = db
        self.username = username
        self.password = password
        self.uid = None
        self._id = 0

    def _call(self, service, method, args):
        self._id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
        }
        resp = requests.post(
            f"{self.url}/jsonrpc",
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=30,
        )
        resp.raise_for_status()
        result = resp.json()
        if result.get("error"):
            err = result["error"]
            msg = err.get("data", {}).get("message", err.get("message", str(err)))
            raise Exception(f"Odoo RPC Error: {msg}")
        return result.get("result")

    def authenticate(self):
        self.uid = self._call("common", "authenticate",
                              [self.db, self.username, self.password, {}])
        if not self.uid:
            raise Exception("Odoo authentication failed")
        logging.info(f"Authenticated as UID {self.uid}")
        return self.uid

    def execute(self, model, method, *args, **kwargs):
        if not self.uid:
            self.authenticate()
        return self._call("object", "execute_kw",
                          [self.db, self.uid, self.password,
                           model, method, list(args), kwargs])

    def search_read(self, model, domain=None, fields=None, limit=0):
        return self.execute(model, "search_read",
                            domain or [], fields=fields or [], limit=limit)

    def create(self, model, vals):
        return self.execute(model, "create", [vals])

    def test_connection(self):
        version = self._call("common", "version", [])
        logging.info(f"Odoo server: {version.get('server_version', '?')}")
        self.authenticate()
        return True


# ══════════════════════════════════════════════════════════════════
#  CONFIG LOADER
# ══════════════════════════════════════════════════════════════════

def load_config():
    if not CONFIG_FILE.exists():
        logging.error("odoo_config.json not found.")
        return None
    try:
        cfg = json.loads(CONFIG_FILE.read_text())
        for k in ("url", "db", "username", "password"):
            if k not in cfg:
                logging.error(f"odoo_config.json missing key: {k}")
                return None
        return cfg
    except Exception as e:
        logging.error(f"Config error: {e}")
        return None


def get_rpc():
    cfg = load_config()
    if not cfg:
        return None
    return OdooRPC(cfg["url"], cfg["db"], cfg["username"], cfg["password"])


# ══════════════════════════════════════════════════════════════════
#  SKILLS
# ══════════════════════════════════════════════════════════════════

def skill_create_invoice(rpc, params):
    """Create customer invoice or vendor bill."""
    partner_name = params.get("partner", params.get("customer", ""))
    inv_type = "out_invoice"
    if any(w in params.get("type", "").lower() for w in ("vendor", "bill", "in_")):
        inv_type = "in_invoice"

    # Find or create partner
    partners = rpc.search_read("res.partner",
                               [("name", "ilike", partner_name)],
                               fields=["id", "name"], limit=1)
    if partners:
        partner_id = partners[0]["id"]
    else:
        partner_id = rpc.create("res.partner", {"name": partner_name})
        logging.info(f"Created partner: {partner_name} (ID: {partner_id})")

    # Parse invoice lines
    lines = []
    for line in params.get("lines", []):
        lines.append((0, 0, {
            "name": line.get("product", line.get("description", "Service")),
            "quantity": float(line.get("quantity", line.get("qty", 1))),
            "price_unit": float(line.get("price", line.get("amount", 0))),
        }))

    # Fallback: single line from amount
    if not lines and params.get("amount"):
        lines.append((0, 0, {
            "name": params.get("description", "Service"),
            "quantity": 1,
            "price_unit": float(params["amount"]),
        }))

    invoice_vals = {
        "move_type": inv_type,
        "partner_id": partner_id,
        "invoice_date": params.get("date", date.today().isoformat()),
        "invoice_line_ids": lines,
    }

    inv_id = rpc.create("account.move", invoice_vals)
    logging.info(f"Invoice created — ID: {inv_id}, type: {inv_type}, partner: {partner_name}")
    return {"invoice_id": inv_id, "type": inv_type, "partner": partner_name}


def skill_account_balance(rpc, params):
    """Query account balances with optional date range."""
    domain = []
    if params.get("date_from"):
        domain.append(("date", ">=", params["date_from"]))
    if params.get("date_to"):
        domain.append(("date", "<=", params["date_to"]))

    moves = rpc.search_read("account.move.line", domain,
                            fields=["account_id", "debit", "credit", "balance"],
                            limit=500)

    # Aggregate by account
    accounts = {}
    for m in moves:
        acc_name = m["account_id"][1] if isinstance(m["account_id"], list) else str(m["account_id"])
        if acc_name not in accounts:
            accounts[acc_name] = {"debit": 0, "credit": 0, "balance": 0}
        accounts[acc_name]["debit"] += m["debit"]
        accounts[acc_name]["credit"] += m["credit"]
        accounts[acc_name]["balance"] += m["balance"]

    return {"accounts": accounts, "total_lines": len(moves)}


def skill_financial_report(rpc, params):
    """Generate trial balance, P&L, or balance sheet summary."""
    report_type = params.get("report", "trial_balance").lower().replace(" ", "_")

    accounts = rpc.search_read("account.account", [],
                               fields=["code", "name", "account_type"],
                               limit=200)

    move_lines = rpc.search_read("account.move.line",
                                 [("parent_state", "=", "posted")],
                                 fields=["account_id", "debit", "credit"],
                                 limit=5000)

    # Aggregate
    totals = {}
    for ml in move_lines:
        acc_id = ml["account_id"][0] if isinstance(ml["account_id"], list) else ml["account_id"]
        if acc_id not in totals:
            totals[acc_id] = {"debit": 0, "credit": 0}
        totals[acc_id]["debit"] += ml["debit"]
        totals[acc_id]["credit"] += ml["credit"]

    # Build report
    lines = []
    for acc in accounts:
        t = totals.get(acc["id"], {"debit": 0, "credit": 0})
        balance = t["debit"] - t["credit"]
        if t["debit"] or t["credit"]:
            lines.append({
                "code": acc["code"],
                "name": acc["name"],
                "type": acc.get("account_type", ""),
                "debit": round(t["debit"], 2),
                "credit": round(t["credit"], 2),
                "balance": round(balance, 2),
            })

    lines.sort(key=lambda x: x["code"])
    return {"report_type": report_type, "lines": lines}


def skill_journal_entry(rpc, params):
    """Post a journal entry with debit/credit lines."""
    journal = rpc.search_read("account.journal",
                              [("type", "=", "general")],
                              fields=["id"], limit=1)
    journal_id = journal[0]["id"] if journal else 1

    je_lines = []
    for line in params.get("lines", []):
        acc_code = line.get("account", "")
        accs = rpc.search_read("account.account",
                               [("code", "=", acc_code)],
                               fields=["id"], limit=1)
        acc_id = accs[0]["id"] if accs else 1

        je_lines.append((0, 0, {
            "account_id": acc_id,
            "name": line.get("label", params.get("description", "Journal Entry")),
            "debit": float(line.get("debit", 0)),
            "credit": float(line.get("credit", 0)),
        }))

    vals = {
        "journal_id": journal_id,
        "date": params.get("date", date.today().isoformat()),
        "line_ids": je_lines,
    }

    move_id = rpc.create("account.move", vals)
    logging.info(f"Journal entry created — ID: {move_id}")
    return {"move_id": move_id}


# ══════════════════════════════════════════════════════════════════
#  TASK FILE PARSER
# ══════════════════════════════════════════════════════════════════

SKILL_MAP = {
    "create_invoice": skill_create_invoice,
    "invoice": skill_create_invoice,
    "account_balance": skill_account_balance,
    "balance": skill_account_balance,
    "financial_report": skill_financial_report,
    "trial_balance": skill_financial_report,
    "profit_loss": skill_financial_report,
    "balance_sheet": skill_financial_report,
    "journal_entry": skill_journal_entry,
    "journal": skill_journal_entry,
}


def parse_task_file(filepath):
    """Parse an Odoo task file into skill + parameters."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"skill": "", "params": {}}

    for line in text.splitlines():
        if line.startswith("skill:"):
            data["skill"] = line.split("skill:", 1)[1].strip().lower()
        elif ":" in line and not line.startswith("#") and not line.startswith("---"):
            key, _, val = line.partition(":")
            key = key.strip().lower().replace(" ", "_")
            val = val.strip()
            if key and val:
                data["params"][key] = val

    # Parse structured lines (product/qty/price)
    lines = []
    for match in re.finditer(
        r"[-*]\s*(.+?)\s*[x×]\s*(\d+)\s*@\s*\$?([\d,.]+)", text
    ):
        lines.append({
            "product": match.group(1).strip(),
            "quantity": match.group(2),
            "price": match.group(3).replace(",", ""),
        })
    if lines:
        data["params"]["lines"] = lines

    # Parse journal lines (account / debit / credit)
    jlines = []
    for match in re.finditer(
        r"(\d{4,6})\s*[|/]\s*([\d,.]+)\s*[|/]\s*([\d,.]+)", text
    ):
        jlines.append({
            "account": match.group(1),
            "debit": match.group(2).replace(",", ""),
            "credit": match.group(3).replace(",", ""),
        })
    if jlines:
        data["params"]["lines"] = jlines

    # Auto-detect skill from keywords if not explicitly set
    if not data["skill"]:
        text_lower = text.lower()
        if "invoice" in text_lower or "bill" in text_lower:
            data["skill"] = "create_invoice"
        elif "journal" in text_lower:
            data["skill"] = "journal_entry"
        elif "balance" in text_lower and "sheet" not in text_lower:
            data["skill"] = "account_balance"
        elif any(w in text_lower for w in ("report", "trial", "p&l", "profit")):
            data["skill"] = "financial_report"

    return data


# ══════════════════════════════════════════════════════════════════
#  LOGGING
# ══════════════════════════════════════════════════════════════════

def log_result(task_name, skill, result, status="OK"):
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    if not ODOO_LOG.exists():
        ODOO_LOG.write_text(
            "# Odoo Integration Log\n\n"
            "| Timestamp | Task | Skill | Status | Details |\n"
            "|---|---|---|---|---|\n",
            encoding="utf-8",
        )
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    details = json.dumps(result)[:120] if isinstance(result, dict) else str(result)[:120]
    row = f"| {now} | {task_name} | {skill} | {status} | {details} |\n"
    with open(ODOO_LOG, "a", encoding="utf-8") as f:
        f.write(row)


def update_dashboard():
    """Increment Odoo Tasks Completed counter."""
    if not DASHBOARD.exists():
        return
    text = DASHBOARD.read_text(encoding="utf-8")
    match = re.search(r"Odoo Tasks Completed\*\*:\s*(\d+)", text)
    if match:
        count = int(match.group(1)) + 1
        text = text.replace(match.group(0), f"Odoo Tasks Completed**: {count}")
        DASHBOARD.write_text(text, encoding="utf-8")


# ══════════════════════════════════════════════════════════════════
#  MAIN PROCESSING
# ══════════════════════════════════════════════════════════════════

def process_tasks():
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    task_files = sorted(NEEDS_ACTION.glob("TASK_odoo_*.md"))
    if not task_files:
        return

    rpc = get_rpc()
    if not rpc:
        return

    try:
        rpc.authenticate()
    except Exception as e:
        logging.error(f"Odoo connection failed: {e}")
        return

    for filepath in task_files:
        try:
            logging.info(f"Processing: {filepath.name}")
            task = parse_task_file(filepath)
            skill_name = task["skill"]
            skill_fn = SKILL_MAP.get(skill_name)

            if not skill_fn:
                logging.error(f"Unknown skill: {skill_name}")
                log_result(filepath.name, skill_name, "Unknown skill", "ERROR")
                continue

            result = skill_fn(rpc, task["params"])
            logging.info(f"✅ {skill_name} completed: {result}")

            # Save result
            DONE.mkdir(exist_ok=True)
            result_name = filepath.name.replace("TASK_odoo_", "ODOO_RESULT_")
            result_path = DONE / result_name
            result_content = (
                f"# Odoo Result: {skill_name}\n\n"
                f"**Task:** {filepath.name}\n"
                f"**Completed:** {datetime.now().isoformat()}\n\n"
                f"```json\n{json.dumps(result, indent=2, default=str)}\n```\n"
            )
            result_path.write_text(result_content, encoding="utf-8")

            # Move original to Done
            filepath.rename(DONE / filepath.name)
            log_result(filepath.name, skill_name, result, "OK")
            update_dashboard()
            logging.info(f"📁 Moved to Done/: {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")
            log_result(filepath.name, task.get("skill", "?"), str(e), "ERROR")


if __name__ == "__main__":
    import sys

    if "--test" in sys.argv:
        rpc = get_rpc()
        if rpc:
            try:
                rpc.test_connection()
                print("✅ Odoo connection successful")
            except Exception as e:
                print(f"❌ Odoo connection failed: {e}")
        sys.exit()

    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    DONE.mkdir(exist_ok=True)

    print("🚀 Odoo Manager STARTED — Watching Needs_Action/Odoo/ every 30s")
    print("   Skills: create_invoice, account_balance, financial_report, journal_entry")
    print("   Test connection: python3 watchers/odoo_manager.py --test")
    print("   Press Ctrl+C to stop")

    while True:
        try:
            process_tasks()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(INTERVAL)
