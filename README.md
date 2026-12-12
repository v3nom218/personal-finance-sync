# Personal Finance Sync

A personal, single-user tool that syncs **my own** bank accounts, balances and transactions from [Plaid](https://plaid.com) into a self-hosted SQLite database.

This is not a public service. No one else's accounts are connected, and no data leaves my own infrastructure apart from the Plaid API calls themselves.

## How it works

- Bank connections are linked once with Plaid Link (via Plaid's [quickstart](https://github.com/plaid/quickstart)), which returns an access token per institution.
- `plaid_sync.py` calls `/accounts/get` and `/transactions/sync` for each token and stores the results in SQLite.
- A cursor is saved per institution, so each run only fetches new, changed or removed transactions.
- Runs as a container on a home server, syncing on a fixed interval.

## Setup

1. Get a `client_id` and Production secret from the Plaid Dashboard (Trial plan).
2. Link each bank with the Plaid quickstart and save the `access_token` for each one.
3. Copy the example env file and fill it in:

   ```bash
   cp .env.example .env
   chmod 600 .env
   ```

4. Run it:

   ```bash
   # One-off run
   pip install -r requirements.txt
   set -a; . ./.env; set +a
   python plaid_sync.py

   # Or as a long-running container (Docker Compose / Dockge)
   docker compose up -d --build
   ```

## Data

| Table      | Contents                                                         |
|------------|------------------------------------------------------------------|
| `accounts` | Account name, last 4 digits, type, current/available balance     |
| `txns`     | Date, description, merchant, amount, category, pending flag      |
| `cursors`  | Sync position per institution                                    |

Amounts follow Plaid's convention: positive = money out, negative = money in.

## Security

- Access tokens and API secrets live only in `.env` (git-ignored, mode 600).
- The database is git-ignored and stays on the host.
- Connections can be reviewed or revoked at any time at [my.plaid.com](https://my.plaid.com).
