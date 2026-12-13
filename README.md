# NKChain

NKChain is a Python-based cryptocurrency settlement and double-entry ledger system.

## Current Status

**As of 26/09/2026** — Double-Entry Core and Settlement Engine (completed)

- **FastAPI Application and Endpoints**: API routes for managing users, wallets, and processing transfers.
  
- **Double-Entry Ledger Engine**: Every transaction, without exception, creates matching debits and credits.
  
- **The Ledger as Source of Truth**: Wallet balances are calculated continuously from immutable ledger entries.
  
- **Financial Integrity Safeguards**:
  - Pre-transfer balance checks prevent overdraws.
    
  - Concurrency protection via pessimistic PostgreSQL row locks (`with_for_update` in `app/services/ledger_service.py`).
    
  - Strict idempotent transaction execution via unique reference tracking.
    
  - Lifecycle state machine with four states: `COMPLETED`, `PENDING`, `FAILED`, `REVERSED`.
    
- **Test Suite**: Automated tests using `pytest`, covering double-entry balance equality, rollback guarantees, insufficient funds, idempotency, and API integration.

## Architecture

NKChain separates API handling, financial business logic, and persistent data storage.

- **API Layer:** FastAPI endpoints handle requests involving users, wallets, and transfers.
- **Ledger Service:** Contains the core transfer-processing and accounting logic.
- **Database Layer:** PostgreSQL stores application records and ledger entries.
- **Ledger-Based Balance Calculation:** Account balances are derived from recorded ledger activity.

## Requirements

- Python 3.14
- FastAPI
- SQLAlchemy
- PostgreSQL
- Pytest
- PgAdmin4
- Uvicorn

  
## Backend Setup

```bash
# clone the repo
git clone https://github.com/kofinanadarkwa/nkchain.git
cd nkchain

# create and activate a virtual environment
Windows:
python -m venv .venv
venv\Scripts\activate

macOS/Linux:
python3 -m venv .venv 
source venv/bin/activate   

# install dependencies
pip install -r requirements.txt

# configure environment variables
copy .env.example .env     # Windows
cp .env.example .env       # macOS/Linux
# then edit .env with your PostgreSQL connection details
(You may use pgAdmin 4 to interact with the database if you wish)

# to start the uvicorn server
run this in the project root directory: uvicorn app.main:app --reload

# to verify that the uvicorn server works
Open your browser:
- API: http://127.0.0.1:8000
- Interactive API documentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

# to stop the uvicorn server
Ctrl + C

Complete any required database initialization or migrations before running the application.
```

## Client Setup
```
On windows:
Open up a separate CLI terminal and change to project root directory.

Activate the same python virtual environment as the backend using venv\Scripts\activate.(Don't create a new virtual enviroment)

Run python -m client.main in the terminal.
```

## Running Tests

```bash
python -m pytest
```

