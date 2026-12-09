# My Household Budget

A personal monthly budget, income, expense, grocery price-comparison, bill, vehicle and reporting application.
Built only with **Python, Streamlit, SQLite, Pandas, Plotly, the Groq API (optional), GitHub and Streamlit Community Cloud**.

All amounts are in Pakistani Rupees (Rs 1,234,567.00), dates are DD-MM-YYYY.

## How your data is kept (read this first)

| Version | Where the database lives | Permanent? |
|---|---|---|
| **Windows laptop (master copy)** | `C:\Users\<you>\AppData\Local\PersonalBudgetApp\budget.db` | **Yes.** Closing the app or switching off the computer does not erase anything. |
| **Streamlit Cloud (optional)** | A file on the cloud server | **No guarantee.** It can disappear when the app restarts, is redeployed or moved to another server. |

* Treat your **laptop as the master copy**. Treat the cloud app as a separate, temporary copy.
* The app also keeps one automatic copy per day (last 15) in `...\PersonalBudgetApp\backups\`. These are on the same computer, so they do **not** replace a backup stored elsewhere.
* Use **Backup and Data -> Download database backup (.db)** regularly and keep the file on a USB drive or your own cloud storage. That single file contains your whole financial history and lets you move to a new computer.

## 1. Run it on Windows

1. Install **Python 3.11 or newer (3.12 recommended)** from python.org. Tick **"Add python.exe to PATH"**.
2. Put `app.py`, `requirements.txt` and the `.streamlit` folder in one folder, e.g. `C:\HouseholdBudget`.
3. Open **Command Prompt** in that folder and run:

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens in your browser (http://localhost:8501). Next time only run `.venv\Scripts\activate` and `streamlit run app.py`.

**Light / dark mode:** click the **⋮** menu (top right) -> **Settings** -> **Theme**.

## 2. Turn on the AI assistant (optional)

The AI assistant uses Groq and only runs when you press a button. Everything else works without it.

1. Create a free key at https://console.groq.com (API Keys).
2. In your app folder copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste your key:

```
GROQ_API_KEY = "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"
GROQ_MODEL = "llama-3.3-70b-versatile"
```

3. Restart the app. If Groq retires a model you will see "model not found": choose a current free model on console.groq.com and enter it in **Settings -> AI model** (no code change needed).

Only a text summary of your recorded figures is sent to Groq (you can preview it on the AI page). The key is never written to the database or the code.

## 3. Moving to a new computer / restoring

1. On the old computer: **Backup and Data -> Download database backup (.db)**.
2. On the new computer: install the app (section 1), open **Backup and Data -> Restore**, choose the `.db` file, tick the confirmation and restore.

Restoring first saves a safety copy of the data it replaces. A **ZIP of CSV files** is also available (readable in Excel).

## 4. Upload to GitHub

1. Sign in at https://github.com -> **New repository** (e.g. `household-budget`). Choose **Private**. Create it.
2. Click **Add file -> Upload files**. Upload **`app.py`, `requirements.txt`, `README.md`, `.gitignore`** and the **`.streamlit/config.toml`** file (create the folder by typing `.streamlit/config.toml` as the file name when uploading/creating a file).
3. **Do not upload** `.streamlit/secrets.toml` or any `.db` file. (`secrets.toml.example` is safe.) Click **Commit changes**.

## 5. Deploy on Streamlit Community Cloud

1. Go to https://share.streamlit.io and sign in with GitHub. Allow access to your repository.
2. Click **Create app** -> choose the repository, branch `main`, main file `app.py`. Under **Advanced settings** choose Python 3.12.
3. In **Advanced settings -> Secrets** paste:

```
GROQ_API_KEY = "gsk_..."
GROQ_MODEL = "llama-3.3-70b-versatile"
```

4. Click **Deploy**.

**Important:** the cloud app starts with an empty database. Because cloud storage is not guaranteed, download a backup after every session where you enter data there. To copy your laptop data to the cloud, restore a laptop backup on the cloud app; to bring cloud entries back, download a cloud backup and use the CSV import (it skips duplicates) rather than overwriting your laptop master copy.

### Updating the app later

Open `app.py` in GitHub -> pencil icon (edit) -> paste the new code -> **Commit changes**. Streamlit Cloud redeploys automatically. On your laptop, replace `app.py` and restart. Your data is untouched by code updates.

## 6. Using the app

* **Dashboard** - income, expenditure, remaining balance, savings and three charts. Open *More details* for budget, bills, trends and month comparison. Change the month in the sidebar.
* **Income / Expenses** - add, edit, delete, filter and search. Custom categories and subcategories are supported (e.g. *Pocket money - Ayesha*). Possible duplicates ask for confirmation.
* **Budget** - set amounts per category; warning at 80 %, alert when exceeded; optional carry-forward of unused amounts.
* **Groceries** - record purchases per shop with tax and discounts; compare shops on cost **per kg / litre / piece**; shopping list; reports; CSV import/export.
* **Bills** - recurring bills with due-date alerts. A bill is only marked paid when you press *Mark as paid*.
* **Vehicles** - fuel, repairs, tolls, parking; fuel cost per km from odometer readings.
* **Reports** - 12 reports, filterable, all downloadable as CSV.

### How grocery prices are compared

Every purchase is converted to its **final payable amount** and divided by the quantity in a common unit, so a 5 kg bag, a 2 kg bag and 500 g packs are compared as Rs per kg.

* *Tax-exclusive price:* tax is added to the price.  *Tax-inclusive price:* tax is extracted from the price.
* *Discount before tax:* tax is charged on the discounted price.  *Discount after tax:* tax is charged on the full price and the discount comes off the final bill.
* Zero-rated or exempt items use a 0 % rate. Other taxes/charges (Rs) can be added per line. Tax rates are configurable in **Settings**.
* "Packet" and "piece" are both counted as one item, so compare packets only when they are the same size.

Comparisons use only prices **you** enter or import. The app does not fetch live market prices.

### Notes

* Grocery purchases, vehicle entries and bill payments automatically create matching expense records, so dashboard totals are always complete. To correct a grocery or vehicle entry, delete it and enter it again.
* *Remaining balance* = opening balance (Settings) + all income - all expenditure up to the end of the selected month.
* Fuel cost per km assumes the tank is filled at each fill-up.
* To keep the database somewhere else (e.g. a OneDrive folder), set the environment variable `BUDGET_DB_PATH` to the full file path before starting the app.
