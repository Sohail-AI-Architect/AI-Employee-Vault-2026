"""
Odoo 19 Accounting Integration — Gold Tier AI Employee
Connects to Odoo via JSON-RPC for accounting automation.

Skills:
  - Create Invoice (customer/vendor)
  - Post Journal Entry
  - Get Account Balance
  - Generate Financial Reports

Pipeline:
  Needs_Action/Odoo/TASK_odoo_*.md
    → odoo_mcp processes task → executes via JSON-RPC
      → Result saved to Done/ → Dashboard updated → Logs/odoo_log.md

Also supports: python3 mcp_servers/odoo_mcp.py --test  (test connection)
"""
import time
import re
import json
import logging
import sys
import xmlrpc.client
from pathlib import Path
from datetime import datetime, date

logging.basicConfig(level=logging.INFO, format='%(asctime)s [ODOO] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action"
ODOO_QUEUE = NEEDS_ACTION / "Odoo"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
DASHBOARD = VAULT / "Dashboard.md"
LOGS_DIR = VAULT / "Logs"
ODOO_LOG = LOGS_DIR / "odoo_log.md"
CONFIG_FILE = VAULT / "odoo_config.json"

SCAN_INTERVAL = 30  # seconds


# ══════════════════════════════════════════════════════════════════
#  PERSISTENT LOG — Logs/odoo_log.md
# ══════════════════════════════════════════════════════════════════

def odoo_log(message: str, level: str = "INFO"):
    """Append a timestamped entry to Logs/odoo_log.md."""
    LOGS_DIR.mkdir(exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    icon = {"INFO": "->", "OK": "OK", "FAIL": "!!", "WARN": "??", "TASK": "##"}
    tag = icon.get(level, "->")
    entry = f"| {now} | {tag} | {message} |\n"

    if not ODOO_LOG.exists():
        header = (
            "# Odoo Accounting Integration — Execution Log\n\n"
            "| Timestamp | St | Event |\n"
            "|---|---|---|\n"
        )
        ODOO_LOG.write_text(header, encoding="utf-8")

    with open(ODOO_LOG, "a", encoding="utf-8") as f:
        f.write(entry)

    logging.info(message)


# ══════════════════════════════════════════════════════════════════
#  ODOO JSON-RPC CLIENT
# ══════════════════════════════════════════════════════════════════

class OdooClient:
    """JSON-RPC client for Odoo 19."""

    def __init__(self):
        self.config = self._load_config()
        self.url = self.config["url"]
        self.db = self.config["db"]
        self.username = self.config["username"]
        self.password = self.config["password"]
        self.uid = None
        self.common = None
        self.models = None

    def _load_config(self) -> dict:
        if not CONFIG_FILE.exists():
            raise FileNotFoundError(f"Missing {CONFIG_FILE}. Create odoo_config.json first.")
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))

    def connect(self) -> bool:
        """Authenticate with Odoo and get UID."""
        try:
            self.common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
            self.uid = self.common.authenticate(self.db, self.username, self.password, {})
            if not self.uid:
                odoo_log("Authentication FAILED — check credentials", "FAIL")
                return False
            self.models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")
            odoo_log(f"Connected to Odoo — uid={self.uid}, db={self.db}", "OK")
            return True
        except Exception as e:
            odoo_log(f"Connection FAILED: {e}", "FAIL")
            return False

    def execute(self, model: str, method: str, *args, **kwargs):
        """Execute an Odoo model method via XML-RPC."""
        if not self.uid or not self.models:
            if not self.connect():
                raise ConnectionError("Not connected to Odoo")
        return self.models.execute_kw(
            self.db, self.uid, self.password,
            model, method, list(args), kwargs
        )

    def search_read(self, model: str, domain: list, fields: list = None, limit: int = 0):
        """Search and read records."""
        kwargs = {}
        if fields:
            kwargs["fields"] = fields
        if limit:
            kwargs["limit"] = limit
        return self.execute(model, "search_read", domain, **kwargs)

    def create(self, model: str, values: dict) -> int:
        """Create a new record."""
        return self.execute(model, "create", [values])

    def write(self, model: str, record_id: int, values: dict) -> bool:
        """Update an existing record."""
        return self.execute(model, "write", [record_id], values)

    def test_connection(self) -> dict:
        """Test connection and return server info."""
        try:
            self.common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
            version = self.common.version()
            self.uid = self.common.authenticate(self.db, self.username, self.password, {})
            return {
                "status": "connected" if self.uid else "auth_failed",
                "server_version": version.get("server_version", "unknown"),
                "uid": self.uid,
                "db": self.db,
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}


# ══════════════════════════════════════════════════════════════════
#  ACCOUNTING SKILLS
# ══════════════════════════════════════════════════════════════════

def create_invoice(client: OdooClient, task: dict) -> dict:
    """Create a customer or vendor invoice in Odoo.

    Expected task fields:
      partner: Partner name or ID
      type: out_invoice (customer) or in_invoice (vendor)
      lines: list of {product, quantity, price}
      due_date: optional
    """
    body = task["body"]
    params = _parse_odoo_params(body)

    # Determine invoice type
    inv_type = params.get("type", "out_invoice")
    if "vendor" in body.lower() or "bill" in body.lower():
        inv_type = "in_invoice"

    # Find or create partner
    partner_name = params.get("partner", params.get("customer", params.get("vendor", "")))
    partner_id = _resolve_partner(client, partner_name)
    if not partner_id:
        return {"status": "error", "message": f"Partner not found: {partner_name}"}

    # Parse invoice lines
    lines = _parse_invoice_lines(body)

    # Build invoice values
    invoice_vals = {
        "move_type": inv_type,
        "partner_id": partner_id,
        "invoice_date": params.get("date", date.today().isoformat()),
        "invoice_line_ids": [],
    }

    if params.get("due_date"):
        invoice_vals["invoice_date_due"] = params["due_date"]

    # Add lines
    for line in lines:
        invoice_vals["invoice_line_ids"].append((0, 0, {
            "name": line["product"],
            "quantity": line.get("quantity", 1),
            "price_unit": line.get("price", 0),
        }))

    # If no lines parsed, create a single line from task title
    if not invoice_vals["invoice_line_ids"]:
        amount = float(params.get("amount", 0))
        invoice_vals["invoice_line_ids"] = [(0, 0, {
            "name": task["title"],
            "quantity": 1,
            "price_unit": amount,
        })]

    invoice_id = client.create("account.move", invoice_vals)
    odoo_log(f"Invoice created: ID={invoice_id}, type={inv_type}, partner={partner_name}", "OK")

    return {
        "status": "success",
        "invoice_id": invoice_id,
        "type": inv_type,
        "partner": partner_name,
    }


def post_journal_entry(client: OdooClient, task: dict) -> dict:
    """Post a journal entry with debit/credit lines.

    Expected task fields:
      journal: Journal name (e.g. "Miscellaneous")
      date: Entry date
      lines: list of {account, debit, credit, label}
    """
    body = task["body"]
    params = _parse_odoo_params(body)

    # Find journal
    journal_name = params.get("journal", "Miscellaneous")
    journals = client.search_read(
        "account.journal",
        [("name", "ilike", journal_name)],
        fields=["id", "name"],
        limit=1,
    )
    journal_id = journals[0]["id"] if journals else False

    if not journal_id:
        # Try default miscellaneous journal
        journals = client.search_read(
            "account.journal",
            [("type", "=", "general")],
            fields=["id", "name"],
            limit=1,
        )
        journal_id = journals[0]["id"] if journals else False

    if not journal_id:
        return {"status": "error", "message": f"Journal not found: {journal_name}"}

    # Parse journal entry lines
    je_lines = _parse_journal_lines(body)

    entry_vals = {
        "move_type": "entry",
        "journal_id": journal_id,
        "date": params.get("date", date.today().isoformat()),
        "ref": params.get("ref", task["title"]),
        "line_ids": [],
    }

    for jl in je_lines:
        account_id = _resolve_account(client, jl.get("account", ""))
        if account_id:
            entry_vals["line_ids"].append((0, 0, {
                "account_id": account_id,
                "name": jl.get("label", task["title"]),
                "debit": float(jl.get("debit", 0)),
                "credit": float(jl.get("credit", 0)),
            }))

    if not entry_vals["line_ids"]:
        return {"status": "error", "message": "No valid journal lines parsed"}

    entry_id = client.create("account.move", entry_vals)

    # Post the entry (confirm it)
    try:
        client.execute("account.move", "action_post", [entry_id])
        odoo_log(f"Journal entry posted: ID={entry_id}", "OK")
    except Exception as e:
        odoo_log(f"Journal entry created but not posted: {e}", "WARN")

    return {
        "status": "success",
        "entry_id": entry_id,
        "journal": journal_name,
    }


def get_account_balance(client: OdooClient, task: dict) -> dict:
    """Get account balance(s) from Odoo.

    Expected task fields:
      account: Account code or name (e.g. "1000" or "Cash")
      date_from: optional start date
      date_to: optional end date
    """
    body = task["body"]
    params = _parse_odoo_params(body)

    account_query = params.get("account", "")
    date_from = params.get("date_from", "")
    date_to = params.get("date_to", date.today().isoformat())

    # Find accounts
    domain = []
    if account_query:
        domain = ["|",
                  ("code", "ilike", account_query),
                  ("name", "ilike", account_query)]

    accounts = client.search_read(
        "account.account",
        domain,
        fields=["id", "code", "name"],
        limit=20,
    )

    if not accounts:
        return {"status": "error", "message": f"No accounts found matching: {account_query}"}

    # Get move lines for each account
    results = []
    for acc in accounts:
        move_domain = [("account_id", "=", acc["id"])]
        if date_from:
            move_domain.append(("date", ">=", date_from))
        if date_to:
            move_domain.append(("date", "<=", date_to))

        lines = client.search_read(
            "account.move.line",
            move_domain,
            fields=["debit", "credit"],
        )

        total_debit = sum(l["debit"] for l in lines)
        total_credit = sum(l["credit"] for l in lines)
        balance = total_debit - total_credit

        results.append({
            "account_code": acc["code"],
            "account_name": acc["name"],
            "debit": round(total_debit, 2),
            "credit": round(total_credit, 2),
            "balance": round(balance, 2),
        })

    odoo_log(f"Account balance retrieved: {len(results)} account(s)", "OK")
    return {"status": "success", "accounts": results}


def generate_financial_report(client: OdooClient, task: dict) -> dict:
    """Generate a financial report (trial balance, P&L summary, balance sheet summary).

    Expected task fields:
      report_type: trial_balance | profit_loss | balance_sheet
      date_from: optional
      date_to: optional
    """
    body = task["body"]
    params = _parse_odoo_params(body)

    report_type = params.get("report_type", "trial_balance")
    if "profit" in body.lower() or "p&l" in body.lower() or "income" in body.lower():
        report_type = "profit_loss"
    elif "balance sheet" in body.lower():
        report_type = "balance_sheet"

    date_to = params.get("date_to", date.today().isoformat())
    date_from = params.get("date_from", f"{date.today().year}-01-01")

    # Get all accounts with move lines
    accounts = client.search_read(
        "account.account",
        [],
        fields=["id", "code", "name", "account_type"],
    )

    report_lines = []
    total_debit = 0
    total_credit = 0

    for acc in accounts:
        move_domain = [
            ("account_id", "=", acc["id"]),
            ("date", ">=", date_from),
            ("date", "<=", date_to),
        ]
        lines = client.search_read(
            "account.move.line",
            move_domain,
            fields=["debit", "credit"],
        )
        if not lines:
            continue

        debit = sum(l["debit"] for l in lines)
        credit = sum(l["credit"] for l in lines)
        balance = debit - credit
        total_debit += debit
        total_credit += credit

        report_lines.append({
            "code": acc["code"],
            "name": acc["name"],
            "type": acc.get("account_type", ""),
            "debit": round(debit, 2),
            "credit": round(credit, 2),
            "balance": round(balance, 2),
        })

    # Sort by account code
    report_lines.sort(key=lambda x: x["code"])

    # Generate report markdown
    ts = int(time.time())
    now = datetime.now()

    report_title = {
        "trial_balance": "Trial Balance",
        "profit_loss": "Profit & Loss Statement",
        "balance_sheet": "Balance Sheet Summary",
    }.get(report_type, "Financial Report")

    md = f"""---
type: odoo_financial_report
report_type: {report_type}
period: {date_from} to {date_to}
generated: {now.isoformat()}
generated_by: Odoo Accounting Integration
---

# {report_title}

**Period:** {date_from} to {date_to}
**Generated:** {now.strftime('%Y-%m-%d %H:%M')}
**Database:** {client.db}

---

| Code | Account | Debit | Credit | Balance |
|---|---|---:|---:|---:|
"""
    for rl in report_lines:
        md += f"| {rl['code']} | {rl['name']} | {rl['debit']:,.2f} | {rl['credit']:,.2f} | {rl['balance']:,.2f} |\n"

    md += f"| | **TOTALS** | **{total_debit:,.2f}** | **{total_credit:,.2f}** | **{(total_debit - total_credit):,.2f}** |\n"
    md += f"\n---\n*Generated by AI Employee — Odoo Accounting Integration*\n"

    report_path = DONE / f"REPORT_ODOO_{report_type}_{ts}.md"
    report_path.write_text(md, encoding="utf-8")
    odoo_log(f"Financial report generated: {report_path.name}", "OK")

    return {
        "status": "success",
        "report_file": report_path.name,
        "report_type": report_type,
        "accounts_count": len(report_lines),
        "total_debit": round(total_debit, 2),
        "total_credit": round(total_credit, 2),
    }


# ══════════════════════════════════════════════════════════════════
#  HELPER PARSERS
# ══════════════════════════════════════════════════════════════════

def _parse_odoo_params(body: str) -> dict:
    """Extract key: value parameters from task body."""
    params = {}
    for line in body.splitlines():
        line = line.strip()
        if ":" in line and not line.startswith("#") and not line.startswith("---"):
            key, _, val = line.partition(":")
            key = key.strip().lower().replace(" ", "_")
            val = val.strip()
            if val:
                params[key] = val
    return params


def _resolve_partner(client: OdooClient, name: str) -> int:
    """Find a partner by name, or create one."""
    if not name:
        return False
    # Try exact match first
    partners = client.search_read(
        "res.partner",
        [("name", "ilike", name)],
        fields=["id", "name"],
        limit=1,
    )
    if partners:
        return partners[0]["id"]
    # Create new partner
    partner_id = client.create("res.partner", {"name": name})
    odoo_log(f"Partner created: {name} (ID={partner_id})")
    return partner_id


def _resolve_account(client: OdooClient, query: str) -> int:
    """Find an account by code or name."""
    if not query:
        return False
    accounts = client.search_read(
        "account.account",
        ["|", ("code", "ilike", query), ("name", "ilike", query)],
        fields=["id"],
        limit=1,
    )
    return accounts[0]["id"] if accounts else False


def _parse_invoice_lines(body: str) -> list:
    """Parse invoice lines from task body.
    Supports formats:
      - product: Widget, quantity: 5, price: 100
      - Widget x5 @ 100
      - | Widget | 5 | 100 |
    """
    lines = []

    # Pattern: product: X, quantity: Y, price: Z
    for m in re.finditer(
        r"product:\s*(.+?),\s*quantity:\s*(\d+(?:\.\d+)?),\s*price:\s*(\d+(?:\.\d+)?)",
        body, re.IGNORECASE
    ):
        lines.append({
            "product": m.group(1).strip(),
            "quantity": float(m.group(2)),
            "price": float(m.group(3)),
        })

    if lines:
        return lines

    # Pattern: Name x Qty @ Price
    for m in re.finditer(
        r"(.+?)\s+x\s*(\d+(?:\.\d+)?)\s*@\s*(\d+(?:\.\d+)?)",
        body, re.IGNORECASE
    ):
        lines.append({
            "product": m.group(1).strip().lstrip("- "),
            "quantity": float(m.group(2)),
            "price": float(m.group(3)),
        })

    if lines:
        return lines

    # Pattern: markdown table | product | qty | price |
    for m in re.finditer(
        r"\|\s*([^|]+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|",
        body
    ):
        name = m.group(1).strip()
        if name.lower() in ("product", "item", "description", "---", ""):
            continue
        lines.append({
            "product": name,
            "quantity": float(m.group(2)),
            "price": float(m.group(3)),
        })

    return lines


def _parse_journal_lines(body: str) -> list:
    """Parse journal entry lines from task body.
    Format: account: X, debit: Y, credit: Z, label: W
    Or table: | Account | Debit | Credit | Label |
    """
    lines = []

    # Key-value format
    for m in re.finditer(
        r"account:\s*(.+?),\s*debit:\s*(\d+(?:\.\d+)?),\s*credit:\s*(\d+(?:\.\d+)?)"
        r"(?:,\s*label:\s*(.+?))?(?:\n|$)",
        body, re.IGNORECASE
    ):
        lines.append({
            "account": m.group(1).strip(),
            "debit": float(m.group(2)),
            "credit": float(m.group(3)),
            "label": (m.group(4) or "").strip(),
        })

    if lines:
        return lines

    # Table format
    for m in re.finditer(
        r"\|\s*([^|]+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|"
        r"(?:\s*([^|]*?)\s*\|)?",
        body
    ):
        name = m.group(1).strip()
        if name.lower() in ("account", "---", ""):
            continue
        lines.append({
            "account": name,
            "debit": float(m.group(2)),
            "credit": float(m.group(3)),
            "label": (m.group(4) or "").strip(),
        })

    return lines


# ══════════════════════════════════════════════════════════════════
#  TASK PROCESSOR
# ══════════════════════════════════════════════════════════════════

def parse_odoo_task(filepath: Path) -> dict:
    """Parse a TASK_odoo_*.md file."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    task = {
        "title": "",
        "priority": "medium",
        "skill": "unknown",
        "body": text.strip(),
        "raw": text,
        "filepath": filepath,
    }

    for line in text.splitlines():
        if line.startswith("task:"):
            task["title"] = line.split("task:", 1)[1].strip()
        elif line.startswith("priority:"):
            task["priority"] = line.split("priority:", 1)[1].strip()
        elif line.startswith("skill:"):
            task["skill"] = line.split("skill:", 1)[1].strip()

    # Extract body after frontmatter
    match = re.search(r"---\n(.*)", text, re.DOTALL)
    if match:
        body = match.group(1).strip()
        if body:
            task["body"] = body

    if not task["title"]:
        task["title"] = filepath.stem.replace("TASK_odoo_", "").replace("_", " ")

    # Auto-detect skill from content
    body_lower = task["body"].lower()
    if task["skill"] == "unknown":
        if any(w in body_lower for w in ["invoice", "bill", "customer invoice", "vendor bill"]):
            task["skill"] = "create_invoice"
        elif any(w in body_lower for w in ["journal entry", "journal", "debit", "credit"]):
            task["skill"] = "journal_entry"
        elif any(w in body_lower for w in ["balance", "account balance", "ledger"]):
            task["skill"] = "account_balance"
        elif any(w in body_lower for w in ["report", "trial balance", "profit", "p&l", "balance sheet", "financial"]):
            task["skill"] = "financial_report"

    return task


def process_odoo_task(filepath: Path, client: OdooClient):
    """Process a single Odoo task file."""
    odoo_log(f"{'='*50}", "TASK")
    odoo_log(f"NEW ODOO TASK: {filepath.name}", "TASK")

    task = parse_odoo_task(filepath)
    odoo_log(f"Title: {task['title']} | Skill: {task['skill']} | Priority: {task['priority']}")

    result = None

    try:
        if task["skill"] == "create_invoice":
            result = create_invoice(client, task)
        elif task["skill"] == "journal_entry":
            result = post_journal_entry(client, task)
        elif task["skill"] == "account_balance":
            result = get_account_balance(client, task)
        elif task["skill"] == "financial_report":
            result = generate_financial_report(client, task)
        else:
            odoo_log(f"Unknown skill: {task['skill']} — attempting auto-detect", "WARN")
            # Default to financial report
            result = generate_financial_report(client, task)

    except Exception as e:
        odoo_log(f"Task execution error: {e}", "FAIL")
        result = {"status": "error", "message": str(e)}

    # Save result
    ts = int(time.time())
    result_md = f"""---
type: odoo_result
task: {task['title']}
skill: {task['skill']}
status: {result.get('status', 'unknown') if result else 'error'}
generated: {datetime.now().isoformat()}
---

# Odoo Task Result: {task['title']}

**Skill:** {task['skill']}
**Status:** {result.get('status', 'unknown') if result else 'error'}
**Executed:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

## Result

```json
{json.dumps(result, indent=2, default=str)}
```

---
*Processed by AI Employee — Odoo Accounting Integration*
"""

    result_path = DONE / f"ODOO_RESULT_{task['skill']}_{ts}.md"
    result_path.write_text(result_md, encoding="utf-8")

    # Move task to Done
    done_path = DONE / filepath.name
    filepath.rename(done_path)
    odoo_log(f"Task moved to Done/: {filepath.name}")

    # Update Dashboard
    if result and result.get("status") == "success":
        update_dashboard(task["skill"])
        odoo_log(f"TASK COMPLETE: {task['title']}", "OK")
    else:
        odoo_log(f"TASK FAILED: {task['title']} — {result}", "FAIL")

    odoo_log(f"{'='*50}", "TASK")


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATER
# ══════════════════════════════════════════════════════════════════

def update_dashboard(skill: str):
    """Update Dashboard.md with Odoo activity."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")

        # Update Odoo Tasks counter
        odoo_match = re.search(r"\*\*Odoo Tasks Completed\*\*:\s*(\d+)", text)
        if odoo_match:
            old = int(odoo_match.group(1))
            text = text.replace(
                f"**Odoo Tasks Completed**: {old}",
                f"**Odoo Tasks Completed**: {old + 1}"
            )

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        # Add to recent activity
        today = datetime.now().strftime("%Y-%m-%d")
        activity_marker = "## Recent Activity\n"
        if activity_marker in text:
            new_entry = f"- [{today}] Odoo: {skill} completed\n"
            text = text.replace(activity_marker, activity_marker + new_entry)

        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)
        DASHBOARD.write_text(text, encoding="utf-8")
        odoo_log("Dashboard.md updated")
    except Exception as e:
        odoo_log(f"Dashboard update error: {e}", "FAIL")


# ══════════════════════════════════════════════════════════════════
#  WATCHER LOOP
# ══════════════════════════════════════════════════════════════════

def scan_odoo_tasks() -> list:
    """Scan Needs_Action/Odoo/ for TASK_odoo_*.md files."""
    ODOO_QUEUE.mkdir(parents=True, exist_ok=True)
    return sorted(ODOO_QUEUE.glob("TASK_odoo_*.md"))


if __name__ == "__main__":
    ODOO_QUEUE.mkdir(parents=True, exist_ok=True)
    DONE.mkdir(exist_ok=True)
    LOGS_DIR.mkdir(exist_ok=True)

    # --test flag: test connection and exit
    if "--test" in sys.argv:
        print("Testing Odoo connection...\n")
        client = OdooClient()
        info = client.test_connection()
        print(json.dumps(info, indent=2))
        if info.get("status") == "connected":
            print(f"\nConnected to Odoo {info['server_version']} (uid={info['uid']})")
            odoo_log(f"Connection test PASSED — Odoo {info['server_version']}", "OK")
        else:
            print(f"\nConnection failed: {info}")
            odoo_log(f"Connection test FAILED: {info}", "FAIL")
        sys.exit(0)

    print("=" * 60)
    print("  ODOO ACCOUNTING INTEGRATION")
    print("  Gold Tier AI Employee")
    print("=" * 60)
    print(f"  Server: {json.loads(CONFIG_FILE.read_text())['url']}")
    print(f"  Database: {json.loads(CONFIG_FILE.read_text())['db']}")
    print(f"  Scan: Needs_Action/Odoo/TASK_odoo_*.md every {SCAN_INTERVAL}s")
    print(f"  Log: Logs/odoo_log.md")
    print(f"  Skills: create_invoice, journal_entry,")
    print(f"          account_balance, financial_report")
    print("=" * 60)
    print("  Drop a TASK_odoo_*.md in Needs_Action/Odoo/ to start")
    print("  Test: python3 mcp_servers/odoo_mcp.py --test")
    print("  Press Ctrl+C to stop\n")

    # Connect to Odoo
    client = OdooClient()
    if not client.connect():
        print("WARNING: Could not connect to Odoo. Will retry on each task.")
        odoo_log("Initial connection failed — will retry per task", "WARN")

    odoo_log("Odoo Accounting Integration STARTED", "TASK")

    tick = 0
    while True:
        try:
            if tick % SCAN_INTERVAL == 0:
                tasks = scan_odoo_tasks()
                if tasks:
                    # Reconnect if needed
                    if not client.uid:
                        client.connect()
                    for task_file in tasks:
                        process_odoo_task(task_file, client)
        except Exception as e:
            logging.error(f"Loop error: {e}")
            odoo_log(f"Loop error: {e}", "FAIL")
        time.sleep(1)
        tick += 1
