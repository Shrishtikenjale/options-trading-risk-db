"""Options Risk Workflow - web interface (Streamlit + SQLAlchemy ORM).

Start it with:   streamlit run app.py
"""
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import config
import pipeline
import services
from models import SessionLocal, engine

st.set_page_config(page_title="Options Risk Workflow", page_icon="📈", layout="wide")


@st.cache_data(ttl=5)
def db_ok():
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return True, ""
    except Exception as e:
        return False, str(e)


ok, err = db_ok()
st.sidebar.title("📈 Options Risk")
if not ok:
    st.error(f"Cannot connect to MySQL. Check the password in config.py.\n\n{err}")
    st.stop()
st.sidebar.success("Connected to MySQL (options_trading)")

PAGES = ["1. Submit a trade", "2. Holdings", "3. Risk alerts & limits",
         "4. Earnings-call insights", "5. Data pipeline"]
page = st.sidebar.radio("Go to", PAGES)
st.sidebar.caption("Database: MySQL 8.0 · ORM: SQLAlchemy 2.0 · ML: TF-IDF + NMF topic model")


# ---------------------------------------------------------------------------
def profile_forms():
    with SessionLocal() as s:
        managers = {t.TraderId: t.Name for t in services.list_traders(s, "RISK_MANAGER")}
    left, right = st.columns(2)
    with left.form("new_trader"):
        st.subheader("New trader profile")
        name = st.text_input("Trader name", max_chars=100)
        email = st.text_input("Email", max_chars=255)
        if st.form_submit_button("Create new trader profile"):
            try:
                with SessionLocal() as s:
                    st.session_state.trade_trader = services.create_trader(s, name, email)
                st.success("Trader created and selected below.")
            except ValueError as exc:
                st.error(str(exc))
            except IntegrityError:
                st.error("That email is already in use. Select the existing trader or use another email.")

    with right.form("new_portfolio"):
        st.subheader("New portfolio")
        name = st.text_input("Portfolio name", max_chars=100)
        strategy = st.text_input("Strategy (optional)", max_chars=100, placeholder="e.g. Covered calls")
        manager = st.selectbox("Risk manager", list(managers), format_func=managers.get)
        st.caption("New portfolios start with no limits. Set them on Risk alerts & limits.")
        if st.form_submit_button("Create portfolio", disabled=not managers):
            try:
                with SessionLocal() as s:
                    st.session_state.trade_portfolio = services.create_portfolio(s, name, strategy, manager)
                st.success("Portfolio created and selected below.")
            except ValueError as exc:
                st.error(str(exc))
            except IntegrityError:
                st.error("That portfolio name is already in use. Choose another name.")


def page_trade():
    st.header("Submit a trade")
    st.caption("UC1: pre-trade risk check → record the trade, or raise a risk alert (Figure 8 workflow)")
    with st.expander("Create new trader profile or portfolio"):
        profile_forms()
    with SessionLocal() as s:
        traders = services.list_traders(s, "TRADER")
        portfolios = services.list_portfolios(s)
        contracts = services.list_contracts(s)
        underlyings = services.list_underlyings(s)

    c1, c2 = st.columns(2)
    tmap = {t.TraderId: f"{t.Name} ({t.Email})" for t in traders}
    pmap = {p.PortfolioId: p.Name for p in portfolios}
    cmap = {c.ContractId: c.label for c in contracts}
    trader_id = c1.selectbox("Trader", list(tmap), format_func=tmap.get, key="trade_trader")
    portfolio_id = c1.selectbox("Portfolio", list(pmap), format_func=pmap.get, key="trade_portfolio")
    strategy = next((p.Strategy for p in portfolios if p.PortfolioId == portfolio_id), None)
    if strategy:
        c1.caption(f"Strategy · {strategy}")
    contract_id = c1.selectbox("Option contract", list(cmap), format_func=cmap.get)
    side = c2.radio("Side", ["BUY", "SELL"], horizontal=True)
    qty = c2.number_input("Quantity (contracts)", min_value=1, value=10, step=1)
    price = c2.number_input("Price per option ($)", min_value=0.0, value=2.50, step=0.05, format="%.2f")

    # Live preview of the risk check (read-only; nothing is saved yet)
    with SessionLocal() as s:
        chk = services.pre_trade_risk_check(s, portfolio_id, contract_id, side, int(qty))
    st.subheader("Pre-trade risk check")
    m = st.columns(4)
    m[0].metric("Current portfolio delta", f"{chk.current_delta:,.0f}")
    m[1].metric("This trade adds", f"{chk.trade_delta:+,.0f}")
    m[2].metric("Projected delta", f"{chk.projected_delta:,.0f}")
    m[3].metric("DELTA limit", f"{float(chk.limit.MaxValue):,.0f}" if chk.limit else "none")
    {"OK": st.success, "FLAG": st.warning, "BLOCK": st.error, "NO_GREEKS": st.error}[chk.status](
        f"**{chk.status}** · {chk.message}")

    if st.button("Submit trade", type="primary"):
        with SessionLocal() as s:
            r = services.submit_trade(s, portfolio_id, contract_id, trader_id,
                                      side, int(qty), float(price))
        if r["status"] == "RECORDED":
            st.success(f"✅ Trade {r['trade_id']} recorded and position updated.")
        elif r["status"] == "FLAGGED":
            st.warning(f"⚠️ Trade {r['trade_id']} recorded and FLAGGED: a risk alert was sent to the risk manager.")
        else:
            st.error(f"⛔ Trade {r['status'].lower()}: {r['message']}")

    with st.expander("Contract not listed? Add a new contract (UC2)"):
        with st.form("new_contract"):
            umap = {u.UnderlyingId: u.Ticker for u in underlyings}
            u_id = st.selectbox("Stock", list(umap), format_func=umap.get)
            t = st.radio("Type", ["CALL", "PUT"], horizontal=True)
            k = st.number_input("Strike price", min_value=0.01, value=100.0)
            e = st.date_input("Expiration date", value=date(2016, 6, 17))
            d = st.number_input("Current delta (from the pricing model)", min_value=-1.0, max_value=1.0, value=0.5)
            if st.form_submit_button("Add contract"):
                with SessionLocal() as s:
                    try:
                        cid = services.add_contract(s, u_id, t, k, e, d)
                        st.success(f"Contract {cid} added. Select it above to trade it.")
                    except Exception as ex:
                        st.error(f"Could not add the contract (it may already exist): {ex.__class__.__name__}")


# ---------------------------------------------------------------------------
def page_holdings():
    st.header("Holdings")
    st.caption("UC6: current positions (view v_current_holdings) and contracts expiring soon")
    with SessionLocal() as s:
        st.dataframe(services.holdings(s), use_container_width=True, hide_index=True)
        c1, c2 = st.columns(2)
        as_of = c1.date_input("As of date", value=date(2016, 5, 1))
        days = c2.slider("Expiring within (days)", 7, 120, 60)
        st.subheader("Expiring soon")
        st.dataframe(services.expiring_contracts(s, as_of, days), use_container_width=True, hide_index=True)
        st.subheader("Recent trades")
        pmap = {p.PortfolioId: p.Name for p in services.list_portfolios(s)}
        pid = st.selectbox("Portfolio", list(pmap), format_func=pmap.get, key="history_portfolio")
        recent = services.recent_trades(s, pid)
        if recent.empty:
            st.info("No trades yet for this portfolio.")
        else:
            st.dataframe(recent, use_container_width=True, hide_index=True)

    st.subheader("End of day (UC5)")
    st.caption("Refreshes the daily summary, saves each portfolio's total delta, vega and market value "
               "to RISK_SNAPSHOT and checks them against the DELTA, VEGA and MARKET_VALUE limits")
    if st.button("Run end-of-day", type="primary"):
        lines, box = [], st.empty()

        def log(msg):
            lines.append(str(msg))
            box.code("\n".join(lines))

        with SessionLocal() as s2:
            try:
                r = services.run_end_of_day(s2, log=log)
                st.success(f"Done: {r['snapshots']} snapshot(s) saved, {r['alerts']} new alert(s).")
            except Exception as e:
                st.error(f"End-of-day run failed: {e}")
    with SessionLocal() as s3:
        snaps = services.snapshot_history(s3, pid)
    st.markdown(f"**Risk snapshots: {pmap[pid]}**")
    if snaps.empty:
        st.info("No snapshots yet. Click 'Run end-of-day'.")
    else:
        st.dataframe(snaps, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
def page_alerts():
    st.header("Risk alerts & limits")
    st.caption("UC3: review and resolve alerts · UC4: set a new limit (old limits kept as history)")
    status = st.radio("Show", ["OPEN", "RESOLVED", "ALL"], horizontal=True)
    with SessionLocal() as s:
        alerts = services.list_alerts(s, status)
        rows = [{
            "AlertId": a.AlertId, "Time": a.AlertTime, "Portfolio": a.limit.portfolio.Name,
            "Metric": a.limit.Metric, "Action": a.Action, "Status": a.Status,
            "Trade": a.trade.contract.label + f" ({a.trade.Side} {a.trade.Quantity})" if a.trade else "",
            "Earnings call": a.document.Title if a.document else "",
            "Details": a.Details or "",
        } for a in alerts]
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("No alerts.")
    else:
        topic = df[df.Metric == "TOPIC_SHIFT"]
        if not topic.empty:
            st.warning(f"🧠 {len(topic)} alert(s) come from the machine learning model (TOPIC_SHIFT).")
        st.dataframe(df, use_container_width=True, hide_index=True)

    open_ids = [r["AlertId"] for r in rows if r["Status"] == "OPEN"]
    if open_ids:
        with st.form("resolve"):
            st.subheader("Resolve an alert")
            aid = st.selectbox("Alert", open_ids)
            note = st.text_input("Decision", placeholder="e.g. Read the call; hedge is adequate, keep position")
            if st.form_submit_button("Mark as resolved"):
                with SessionLocal() as s:
                    services.resolve_alert(s, aid, note)
                st.success(f"Alert {aid} resolved.")
                st.rerun()

    st.subheader("Risk limits")
    with SessionLocal() as s:
        st.dataframe(services.limits_table(s), use_container_width=True, hide_index=True)
        portfolios = services.list_portfolios(s)
    with st.form("limit"):
        c1, c2, c3 = st.columns(3)
        pmap = {p.PortfolioId: p.Name for p in portfolios}
        p_id = c1.selectbox("Portfolio", list(pmap), format_func=pmap.get)
        metric = c2.selectbox("Metric", ["DELTA", "GAMMA", "VEGA", "THETA", "MARKET_VALUE", "TOPIC_SHIFT"])
        val = c3.number_input("New maximum", min_value=0.000001, value=5000.0,
                              help="For TOPIC_SHIFT use a fraction, e.g. 0.10 = 10 percentage points")
        if st.form_submit_button("Set new limit"):
            with SessionLocal() as s:
                services.set_limit(s, p_id, metric, val)
            st.success("New limit saved; the previous one stays in the history.")
            st.rerun()


# ---------------------------------------------------------------------------
def page_insights():
    st.header("Earnings-call insights")
    st.caption("Topic model results stored in MySQL (MODEL_RUN, MODEL_TOPIC, CALL_TOPIC_WEIGHT)")
    with SessionLocal() as s:
        runs = services.list_runs(s)
        if not runs:
            st.info("No model results yet. Open '5. Data pipeline' and load the Part 3 results first.")
            return
        rmap = {r.RunId: r for r in runs}
        run_id = st.selectbox("Model run", list(rmap), format_func=lambda i: f"{rmap[i].RunName} · "
                              f"{rmap[i].NumCalls} calls · trained {rmap[i].TrainedAt:%Y-%m-%d %H:%M}")
        run = s.get(services.ModelRun, run_id)
        ticker = st.selectbox("Stock", ["AAPL", "MSFT", "AMZN", "NVDA"])
        df = services.call_weights(s, run.RunId, ticker)
        topics = pd.DataFrame([{"Topic": t.TopicNo, "Label": t.Label, "Top terms": t.TopTerms or ""}
                               for t in run.topics])
    if df.empty:
        st.info("No calls for this stock in this run.")
        return
    avg = df.groupby("Label").Weight.mean().sort_values(ascending=False)
    chosen = st.multiselect("Topics", list(avg.index), default=list(avg.index[:4]))
    wide = (df[df.Label.isin(chosen)].assign(Date=lambda d: pd.to_datetime(d.DatePublished).dt.date)
            .pivot_table(index="Date", columns="Label", values="Weight") * 100)
    st.line_chart(wide, y_label="Share of call Q&A (%)")

    calls = df[["DocumentId", "DatePublished"]].drop_duplicates().sort_values("DatePublished")
    if len(calls) >= 2:
        last, prev = calls.DocumentId.iloc[-1], calls.DocumentId.iloc[-2]
        w = df.pivot_table(index="Label", columns="DocumentId", values="Weight")
        ch = ((w[last] - w[prev]) * 100).sort_values(ascending=False).round(1)
        st.subheader(f"Latest call vs previous call ({pd.to_datetime(calls.DatePublished.iloc[-1]):%Y-%m-%d})")
        st.dataframe(pd.DataFrame({"Change (pts)": ch, "Latest (%)": (w[last] * 100).round(1)}),
                     use_container_width=True)
    st.subheader("Topics in this run")
    st.dataframe(topics, use_container_width=True, hide_index=True)
    st.caption("Topic weights show what a company emphasised, not a price forecast. A person makes every decision.")


# ---------------------------------------------------------------------------
def page_pipeline():
    st.header("Data pipeline")
    st.caption("New transcripts in S3 → re-train the topic model → results into MySQL → TOPIC_SHIFT alerts")
    with SessionLocal() as s:
        new, run = pipeline.find_new_transcripts(s)
        runs = services.list_runs(s)
    c = st.columns(3)
    c[0].metric("Transcripts on disk", len(pipeline.transcript_files()))
    c[1].metric("Latest model run", run.RunName if run else "none")
    c[2].metric("New (not yet in the model)", len(new) if run else "-")
    if run and new:
        st.write("New files:", ", ".join(new))

    log_box = st.empty()
    lines = []

    def log(msg):
        lines.append(str(msg))
        log_box.code("\n".join(lines))

    b1, b2, b3 = st.columns(3)
    if b1.button(
        "Check transcripts",
        type="primary",
        help="Check for new transcripts and retrain the model if any are found.",
    ):
        with st.spinner("Running the pipeline..."):
            try:
                r = pipeline.run_pipeline(log=log)
                st.success(f"Done: {r}")
            except Exception as e:
                st.error(f"Pipeline failed: {e}")
    if b2.button("Force re-training"):
        with st.spinner("Re-training..."):
            try:
                st.success(f"Done: {pipeline.run_pipeline(force=True, log=log)}")
            except Exception as e:
                st.error(f"Pipeline failed: {e}")
    if b3.button("Load Part 3 results (first-time setup)"):
        try:
            st.success(f"Done: {pipeline.load_existing(log=log)}")
        except Exception as e:
            st.error(f"Could not load the results: {e}")

    st.subheader("Model run history")
    st.dataframe(pd.DataFrame([{"RunId": r.RunId, "RunName": r.RunName, "Algorithm": r.Algorithm,
                                "Topics": r.NumTopics, "Calls": r.NumCalls, "TrainedAt": r.TrainedAt,
                                "Results file (AssetId)": r.OutputAssetId} for r in runs]),
                 use_container_width=True, hide_index=True)


{PAGES[0]: page_trade, PAGES[1]: page_holdings, PAGES[2]: page_alerts,
 PAGES[3]: page_insights, PAGES[4]: page_pipeline}[page]()
