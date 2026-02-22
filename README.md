# Box → Excel (in-memory) → Dual-axis Time Series (Streamlit)

This Streamlit app reads an Excel file directly from **Box** using a **File ID**, loads it **in memory** (no file is saved to disk), and plots two time series on **dual y-axes**:

- `BD0_CH0` → **Fluid Temp. (F)** (left axis)
- `BD0_CH1` → **Mass Flow Rate (lbm/hr)** (right axis)

It supports **independent smoothing per series** (rolling mean/median or time-weighted EWMA), then optional **resampling** (after smoothing), and a date-range filter.

## Files

- `app.py` — Streamlit application
- `requirements.txt` — Python dependencies
- `.streamlit/secrets.toml.template` — template for secrets (DO NOT commit real secrets)
- `.gitignore` — ignores secrets

## Setup

1. Create a virtual environment (recommended):

```bash
python -m venv .venv
source .venv/bin/activate  # macOS/Linux
# .venv\Scripts\activate  # Windows
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Configure secrets:

Copy the template file and fill in your values:

```bash
cp .streamlit/secrets.toml.template .streamlit/secrets.toml
```

Edit `.streamlit/secrets.toml` and paste your Box token and file id.

> ⚠️ **Security tip**: Never commit `secrets.toml` to source control.

4. Run the app:

```bash
streamlit run app.py
```

## Expected Data Columns

Your Excel sheet must include:

- `datetime` (datetime-like)
- `BD0_CH0`
- `BD0_CH1`

## Notes

- If your data has irregular timestamps / missing rows, smoothing uses **time-based windows** (e.g., `10min`) so results remain consistent.
- The app can optionally insert NaNs across large gaps to avoid drawing lines through downtime.
