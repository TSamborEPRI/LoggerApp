import io
import requests
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots

BOX_API_BASE = "https://api.box.com/2.0"

# Raw Box column names and friendly display names
LEFT_COL = "BD0_CH0"   # Fluid temp
RIGHT_COL = "BD0_CH1"  # Mass flow
LEFT_NAME = "Fluid Temp. (F)"
RIGHT_NAME = "Mass Flow Rate (lbm/hr)"


def download_box_file_bytes(file_id: str, access_token: str) -> bytes:
    """Download file content from Box into memory (bytes)."""
    url = f"{BOX_API_BASE}/files/{file_id}/content"
    headers = {"Authorization": f"Bearer {access_token}"}
    resp = requests.get(url, headers=headers, allow_redirects=True, timeout=60)
    resp.raise_for_status()
    return resp.content


@st.cache_data(ttl=300, show_spinner=False)
def list_excel_sheets(file_id: str, access_token: str) -> list[str]:
    file_bytes = download_box_file_bytes(file_id, access_token)
    xls = pd.ExcelFile(io.BytesIO(file_bytes), engine="openpyxl")
    return xls.sheet_names


@st.cache_data(ttl=300, show_spinner=False)
def load_excel_df(file_id: str, access_token: str, sheet_name=None) -> pd.DataFrame:
    file_bytes = download_box_file_bytes(file_id, access_token)
    return pd.read_excel(io.BytesIO(file_bytes), engine="openpyxl", sheet_name=sheet_name)


def smooth_series_time(
    s: pd.Series,
    method: str,
    window: str = "10min",
    halflife: str = "10min",
    center: bool = False,
    min_periods: int = 1,
) -> pd.Series:
    """Time-aware smoothing robust to irregular timestamps."""
    if method == "None":
        return s

    if method == "Rolling mean":
        return s.rolling(window=window, min_periods=min_periods, center=center).mean()

    if method == "Rolling median":
        return s.rolling(window=window, min_periods=min_periods, center=center).median()

    if method == "EWMA (time-weighted)":
        # Only applicable to mean(). Requires monotonic datetime index.
        return s.ewm(halflife=halflife, times=s.index, adjust=True).mean()

    return s


def add_gap_nans(ts: pd.DataFrame, gap_threshold: str) -> pd.DataFrame:
    """Insert NaNs after large gaps to avoid drawing lines across downtime."""
    if gap_threshold == "Off":
        return ts

    thresh = pd.to_timedelta(gap_threshold)
    idx = ts.index
    if len(idx) < 2:
        return ts

    gaps = idx.to_series().diff() > thresh
    if not gaps.any():
        return ts

    # Create a new index with extra timestamps at gap boundaries
    rows = [ts]
    gap_points = idx[gaps.fillna(False)]
    # Insert a NaN row just before each gap point
    nan_rows = []
    for t in gap_points:
        nan_rows.append(pd.DataFrame({c: [pd.NA] for c in ts.columns}, index=[t - pd.Timedelta(nanoseconds=1)]))
    out = pd.concat(rows + nan_rows).sort_index()
    return out


def main():
    st.set_page_config(page_title="Box Time Series (Dual Axis)", layout="wide")
    st.title("📦 Box File ID → Excel (in-memory) → Time Series (Dual Axis)")

    # Defaults from secrets, if configured
    default_token = st.secrets.get("box", {}).get("access_token", "")
    default_file_id = st.secrets.get("box", {}).get("file_id", "")

    with st.sidebar:
        st.header("Box")
        access_token = st.text_input("Access Token", value=default_token, type="password")
        file_id = st.text_input("File ID", value=default_file_id)

        st.divider()
        st.header("Excel")
        sheet_mode = st.radio("Sheet selection", ["First sheet", "Choose…"], index=0)
        sheet_name = None
        if sheet_mode == "Choose…" and access_token and file_id:
            try:
                with st.spinner("Listing sheets…"):
                    sheets = list_excel_sheets(file_id, access_token)
                sheet_name = st.selectbox("Select sheet", sheets)
            except Exception as e:
                st.warning(f"Could not list sheets: {e}")

        st.divider()
        st.header("Smoothing (smooth first → then resample)")

        st.subheader(LEFT_NAME)
        temp_method = st.selectbox(
            "Method (Temp)",
            ["None", "Rolling mean", "Rolling median", "EWMA (time-weighted)"],
            index=1,
        )
        temp_window_min = st.number_input("Window minutes (Temp)", min_value=0.5, value=10.0, step=0.5)
        temp_halflife_min = st.number_input("EWMA half-life minutes (Temp)", min_value=0.5, value=10.0, step=0.5)
        temp_center = st.checkbox("Center window (Temp)", value=False)

        st.subheader(RIGHT_NAME)
        flow_method = st.selectbox(
            "Method (Flow)",
            ["None", "Rolling mean", "Rolling median", "EWMA (time-weighted)"],
            index=3,
        )
        flow_window_min = st.number_input("Window minutes (Flow)", min_value=0.5, value=5.0, step=0.5)
        flow_halflife_min = st.number_input("EWMA half-life minutes (Flow)", min_value=0.5, value=7.5, step=0.5)
        flow_center = st.checkbox("Center window (Flow)", value=False)

        st.divider()
        st.header("Resample (after smoothing)")
        resample = st.selectbox("Resample", ["None", "1 min", "5 min", "15 min", "Hourly", "Daily"], index=0)
        agg = st.selectbox("Aggregation", ["mean", "sum", "median", "min", "max"], index=0)

        st.divider()
        st.header("Plot")
        show_markers = st.checkbox("Show markers", value=False)
        overlay_raw = st.checkbox("Overlay raw series (dashed)", value=False)
        gap_break = st.selectbox("Break lines across gaps", ["Off", "2min", "5min", "10min", "30min"], index=1)

    if not access_token or not file_id:
        st.info("Enter your Box Access Token and File ID in the sidebar (or set them in .streamlit/secrets.toml).")
        return

    # Load
    try:
        with st.spinner("Loading Excel from Box into memory…"):
            df = load_excel_df(file_id, access_token, sheet_name=sheet_name)
    except Exception as e:
        st.error(f"Failed to load Excel from Box: {e}")
        return

    st.subheader("Data Preview")
    st.dataframe(df, use_container_width=True)

    # Validate columns
    required = {"datetime", LEFT_COL, RIGHT_COL}
    missing = [c for c in required if c not in df.columns]
    if missing:
        st.error(f"Missing required column(s): {missing}")
        st.stop()

    # Ensure datetime dtype
    if not pd.api.types.is_datetime64_any_dtype(df["datetime"]):
        df = df.copy()
        df["datetime"] = pd.to_datetime(df["datetime"], errors="coerce", infer_datetime_format=True)

    df = df.dropna(subset=["datetime"]).sort_values("datetime")
    if df.empty:
        st.warning("No valid rows after datetime parsing.")
        return

    # Date range filter
    st.subheader("Date Range")
    min_dt, max_dt = df["datetime"].min(), df["datetime"].max()
    start_date, end_date = st.date_input(
        "Filter",
        value=(min_dt.date(), max_dt.date()),
        min_value=min_dt.date(),
        max_value=max_dt.date(),
    )

    mask = (df["datetime"].dt.date >= start_date) & (df["datetime"].dt.date <= end_date)
    df_f = df.loc[mask, ["datetime", LEFT_COL, RIGHT_COL]].copy()
    if df_f.empty:
        st.warning("No data in the selected date range.")
        return

    # Build raw time series
    ts_raw = df_f.set_index("datetime").sort_index()
    ts_raw[LEFT_COL] = pd.to_numeric(ts_raw[LEFT_COL], errors="coerce")
    ts_raw[RIGHT_COL] = pd.to_numeric(ts_raw[RIGHT_COL], errors="coerce")

    # Handle duplicate timestamps (average duplicates)
    ts_raw = ts_raw.groupby(level=0).mean()

    # Smooth first
    temp_window = f"{temp_window_min}min"
    temp_halflife = f"{temp_halflife_min}min"
    flow_window = f"{flow_window_min}min"
    flow_halflife = f"{flow_halflife_min}min"

    ts_smooth = ts_raw.copy()
    ts_smooth[LEFT_COL] = smooth_series_time(ts_raw[LEFT_COL], temp_method, window=temp_window, halflife=temp_halflife, center=temp_center)
    ts_smooth[RIGHT_COL] = smooth_series_time(ts_raw[RIGHT_COL], flow_method, window=flow_window, halflife=flow_halflife, center=flow_center)

    # Resample after smoothing (optional)
    if resample != "None":
        rule_map = {"1 min": "1T", "5 min": "5T", "15 min": "15T", "Hourly": "H", "Daily": "D"}
        rule = rule_map[resample]
        ts_plot = getattr(ts_smooth.resample(rule), agg)()
    else:
        ts_plot = ts_smooth

    # Optional: break lines across big gaps
    ts_plot_gapped = add_gap_nans(ts_plot, gap_break)

    # Dual-axis plot
    st.subheader("Chart")
    fig = make_subplots(specs=[[{"secondary_y": True}]])

    if overlay_raw:
        fig.add_trace(
            go.Scatter(
                x=ts_raw.index,
                y=ts_raw[LEFT_COL],
                name=f"{LEFT_NAME} (raw)",
                mode="lines",
                line=dict(color="#1f77b4", width=1, dash="dot"),
                opacity=0.35,
            ),
            secondary_y=False,
        )
        fig.add_trace(
            go.Scatter(
                x=ts_raw.index,
                y=ts_raw[RIGHT_COL],
                name=f"{RIGHT_NAME} (raw)",
                mode="lines",
                line=dict(color="#ff7f0e", width=1, dash="dot"),
                opacity=0.35,
            ),
            secondary_y=True,
        )

    mode = "lines+markers" if show_markers else "lines"

    fig.add_trace(
        go.Scatter(
            x=ts_plot_gapped.index,
            y=ts_plot_gapped[LEFT_COL],
            name=LEFT_NAME,
            mode=mode,
            line=dict(color="#1f77b4", width=2),
        ),
        secondary_y=False,
    )

    fig.add_trace(
        go.Scatter(
            x=ts_plot_gapped.index,
            y=ts_plot_gapped[RIGHT_COL],
            name=RIGHT_NAME,
            mode=mode,
            line=dict(color="#ff7f0e", width=2),
        ),
        secondary_y=True,
    )

    fig.update_yaxes(title_text=LEFT_NAME, secondary_y=False)
    fig.update_yaxes(title_text=RIGHT_NAME, secondary_y=True)
    fig.update_xaxes(title_text="datetime")

    fig.update_layout(
        title="Fluid Temperature & Mass Flow Rate — Dual Axis (Smooth First → Then Resample)",
        hovermode="x unified",
        legend_title_text="Series",
        margin=dict(l=10, r=10, t=50, b=10),
    )

    st.plotly_chart(fig, use_container_width=True)

    st.subheader("Download transformed data")
    out_csv = ts_plot.reset_index().to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download CSV",
        data=out_csv,
        file_name="time_series_transformed.csv",
        mime="text/csv",
    )


if __name__ == "__main__":
    main()
