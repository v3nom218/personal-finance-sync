#!/usr/bin/env python3
"""Sync my own bank accounts and transactions from Plaid into a local SQLite database.

Single-user, personal tool. Uses /transactions/sync with a saved cursor per Item,
so each run only fetches what changed since the last run.
"""
import json
import logging
import os
import sqlite3
import sys
import time

from plaid import Plaid, PlaidEnvironment
from plaid.core.api_error import ApiError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("plaid_sync")

ENVIRONMENTS = {"production": PlaidEnvironment.PRODUCTION, "sandbox": PlaidEnvironment.SANDBOX}
MAX_SYNC_ATTEMPTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS cursors (
  item TEXT PRIMARY KEY,
  cursor TEXT
);
CREATE TABLE IF NOT EXISTS accounts (
  account_id TEXT PRIMARY KEY,
  item TEXT,
  name TEXT,
  mask TEXT,
  type TEXT,
  subtype TEXT,
  current_balance REAL,
  available_balance REAL,
  currency TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS txns (
  id TEXT PRIMARY KEY,
  item TEXT,
  account_id TEXT,
  date TEXT,
  name TEXT,
  merchant TEXT,
  amount REAL,          -- Plaid convention: positive = money out, negative = money in
  category TEXT,
  category_detail TEXT,
  pending INTEGER
);
CREATE INDEX IF NOT EXISTS idx_txns_date ON txns(date);
"""


def make_client() -> Plaid:
    env = os.environ.get("PLAID_ENV", "production").lower()
    return Plaid(
        environment=ENVIRONMENTS[env],
        client_id=os.environ["PLAID_CLIENT_ID"],
        secret=os.environ["PLAID_SECRET"],
        timeout=60,
        max_retries=2,
    )


def error_code(exc: ApiError) -> str:
    body = exc.body
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return "UNKNOWN"
    if isinstance(body, dict):
        return body.get("error_code", "UNKNOWN")
    return getattr(body, "error_code", None) or "UNKNOWN"


def as_dict(model) -> dict:
    return model.model_dump() if hasattr(model, "model_dump") else model.dict()


def sync_accounts(client, db, item, token):
    resp = as_dict(client.accounts.get(access_token=token))
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    for a in resp["accounts"]:
        b = a["balances"]
        db.execute(
            "INSERT OR REPLACE INTO accounts VALUES (?,?,?,?,?,?,?,?,?,?)",
            (a["account_id"], item, a["name"], a.get("mask"), str(a["type"]),
             a.get("subtype") and str(a["subtype"]), b.get("current"), b.get("available"),
             b.get("iso_currency_code"), now),
        )


def fetch_updates(client, token, cursor):
    """Page through /transactions/sync from `cursor`. Returns (added, modified, removed, next_cursor)."""
    added, modified, removed = [], [], []
    more = True
    while more:
        kwargs = {"access_token": token}
        if cursor:
            kwargs["cursor"] = cursor
        r = as_dict(client.transactions.sync(**kwargs))
        added += r["added"]
        modified += r["modified"]
        removed += r["removed"]
        cursor, more = r["next_cursor"], r["has_more"]
    return added, modified, removed, cursor


def sync_transactions(client, db, item, token):
    row = db.execute("SELECT cursor FROM cursors WHERE item=?", (item,)).fetchone()
    start_cursor = row[0] if row else ""
    for attempt in range(1, MAX_SYNC_ATTEMPTS + 1):
        try:
            added, modified, removed, cursor = fetch_updates(client, token, start_cursor)
            break
        except ApiError as exc:
            # Plaid requires restarting the whole page loop from the original cursor here.
            if error_code(exc) == "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION" and attempt < MAX_SYNC_ATTEMPTS:
                log.warning("%s: data changed mid-sync, restarting (attempt %d)", item, attempt + 1)
                time.sleep(2)
                continue
            raise
    for t in added + modified:
        pfc = t.get("personal_finance_category") or {}
        db.execute(
            "INSERT OR REPLACE INTO txns VALUES (?,?,?,?,?,?,?,?,?,?)",
            (t["transaction_id"], item, t["account_id"], str(t["date"]), t["name"],
             t.get("merchant_name"), t["amount"], pfc.get("primary"),
             pfc.get("detailed"), int(bool(t["pending"]))),
        )
    for t in removed:
        db.execute("DELETE FROM txns WHERE id=?", (t["transaction_id"],))
    # Cursor is saved in the same commit as the data, so a failed run retries cleanly.
    db.execute("INSERT OR REPLACE INTO cursors VALUES (?,?)", (item, cursor))
    return len(added), len(modified), len(removed)


def run_once() -> int:
    tokens = json.loads(os.environ["PLAID_ACCESS_TOKENS"])
    client = make_client()
    db = sqlite3.connect(os.environ.get("DB_PATH", "finance.db"))
    db.executescript(SCHEMA)
    failures = 0
    for item, token in tokens.items():
        try:
            sync_accounts(client, db, item, token)
            a, m, r = sync_transactions(client, db, item, token)
            db.commit()
            log.info("%s: +%d added, %d modified, %d removed", item, a, m, r)
        except ApiError as exc:
            db.rollback()
            failures += 1
            code = error_code(exc)
            if code == "ITEM_LOGIN_REQUIRED":
                log.error("%s: bank connection needs re-auth (run Link in update mode)", item)
            else:
                log.error("%s: Plaid error %s", item, code)
    db.close()
    return failures


def main():
    interval_h = float(os.environ.get("SYNC_INTERVAL_HOURS", "0"))
    if interval_h <= 0:
        sys.exit(1 if run_once() else 0)
    while True:
        run_once()
        log.info("sleeping %.1f hours", interval_h)
        time.sleep(interval_h * 3600)


if __name__ == "__main__":
    main()
