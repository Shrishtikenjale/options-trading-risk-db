"""Business logic of the workflow application (used by the web pages).

Every function takes an open SQLAlchemy Session, so each page decides where a
transaction starts and ends.
"""
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from decimal import Decimal
from typing import Optional

import pandas as pd
from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import Session, selectinload

import config
from models import (CallTopicWeight, Document, Greeks, ModelRun, ModelTopic, OptionContract,
                    OptionQuote, Portfolio, Position, RiskAlert, RiskLimit, RiskSnapshot, Trade,
                    Trader, Underlying, document_underlying, v_current_holdings)


# ---------------------------------------------------------------------------
# Lookups used by the forms
# ---------------------------------------------------------------------------
def list_traders(s: Session, role: Optional[str] = None):
    q = select(Trader).order_by(Trader.Name)
    if role:
        q = q.where(Trader.Role == role)
    return s.scalars(q).all()


def list_portfolios(s: Session):
    return s.scalars(select(Portfolio).order_by(Portfolio.Name)).all()


def create_trader(s: Session, name: str, email: str) -> int:
    name, email = name.strip(), email.strip()
    if not name or len(name) > 100:
        raise ValueError("Enter a trader name of up to 100 characters.")
    if len(email) > 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid email address.")
    with s.begin():
        trader = Trader(Name=name, Email=email, Role="TRADER")
        s.add(trader)
        s.flush()
        return trader.TraderId


def create_portfolio(s: Session, name: str, strategy: str, manager_id: int) -> int:
    name, strategy = name.strip(), strategy.strip()
    if not name or len(name) > 100 or len(strategy) > 100:
        raise ValueError("Enter a portfolio name. Name and strategy can each be up to 100 characters.")
    with s.begin():
        manager = s.get(Trader, manager_id)
        if not manager or manager.Role != "RISK_MANAGER":
            raise ValueError("Choose an existing risk manager.")
        portfolio = Portfolio(Name=name, Strategy=strategy or None, ManagerId=manager_id,
                              CreatedDate=datetime.now())
        s.add(portfolio)
        s.flush()
        return portfolio.PortfolioId


def list_contracts(s: Session):
    # underlying is loaded in the same query (lazy="joined"), so building the
    # labels does not send one extra query per contract (no N+1 problem)
    return s.scalars(select(OptionContract).order_by(OptionContract.ContractId)).unique().all()


def list_underlyings(s: Session):
    return s.scalars(select(Underlying).order_by(Underlying.Ticker)).all()


def current_limit(s: Session, portfolio_id: int, metric: str, as_of: Optional[datetime] = None):
    """The limit in force = the newest row with EffectiveDate <= now.
    Uses the unique index (PortfolioId, Metric, EffectiveDate): MySQL reads one index entry."""
    as_of = as_of or datetime.now()
    return s.scalars(
        select(RiskLimit)
        .where(RiskLimit.PortfolioId == portfolio_id, RiskLimit.Metric == metric,
               RiskLimit.EffectiveDate <= as_of)
        .order_by(RiskLimit.EffectiveDate.desc()).limit(1)
    ).first()


def latest_greeks_subquery():
    """Newest Greeks row per contract (served by the GREEKS primary key)."""
    newest = (select(Greeks.ContractId, func.max(Greeks.CalcTime).label("CalcTime"))
              .group_by(Greeks.ContractId).subquery())
    return (select(Greeks.ContractId, Greeks.Delta)
            .join(newest, (Greeks.ContractId == newest.c.ContractId)
                  & (Greeks.CalcTime == newest.c.CalcTime))
            .subquery())


# ---------------------------------------------------------------------------
# UC1: pre-trade risk check and trade submission
# ---------------------------------------------------------------------------
@dataclass
class RiskCheck:
    status: str                 # OK, FLAG, BLOCK, NO_GREEKS
    current_delta: float
    trade_delta: float
    projected_delta: float
    limit: Optional[RiskLimit]
    message: str


def pre_trade_risk_check(s: Session, portfolio_id: int, contract_id: int, side: str, qty: int) -> RiskCheck:
    g = latest_greeks_subquery()
    # One query: every position of the portfolio with its contract multiplier and newest delta
    rows = s.execute(
        select(Position.Quantity, OptionContract.Multiplier, g.c.Delta)
        .join(OptionContract, OptionContract.ContractId == Position.ContractId)
        .join(g, g.c.ContractId == Position.ContractId, isouter=True)
        .where(Position.PortfolioId == portfolio_id)
    ).all()
    current = sum(q * m * float(d or 0) for q, m, d in rows)

    new = s.execute(
        select(OptionContract.Multiplier, g.c.Delta)
        .join(g, g.c.ContractId == OptionContract.ContractId, isouter=True)
        .where(OptionContract.ContractId == contract_id)
    ).first()
    limit = current_limit(s, portfolio_id, "DELTA")
    if new is None or new.Delta is None:
        return RiskCheck("NO_GREEKS", current, 0, current, limit,
                         "No Greeks are available for this contract, so its risk cannot be checked.")
    signed = qty if side == "BUY" else -qty
    trade_delta = signed * new.Multiplier * float(new.Delta)
    projected = current + trade_delta

    if limit is None:
        return RiskCheck("OK", current, trade_delta, projected, None, "No DELTA limit is set for this portfolio.")
    max_v = float(limit.MaxValue)
    if abs(projected) <= max_v:
        return RiskCheck("OK", current, trade_delta, projected, limit, "Within the DELTA limit.")
    over = abs(projected) / max_v - 1
    if over <= config.BLOCK_IF_OVER:
        return RiskCheck("FLAG", current, trade_delta, projected, limit,
                         f"Breaches the DELTA limit by {over:.0%}: the trade is recorded and flagged for review.")
    return RiskCheck("BLOCK", current, trade_delta, projected, limit,
                     f"Breaches the DELTA limit by {over:.0%}: the trade is blocked.")


def submit_trade(s: Session, portfolio_id: int, contract_id: int, trader_id: int,
                 side: str, qty: int, price: float) -> dict:
    """The whole UC1 workflow in ONE transaction: risk check, TRADE insert,
    POSITION update and (if needed) RISK_ALERT insert all succeed or all fail."""
    now = datetime.now().replace(microsecond=0)
    with s.begin():
        # Lock this position row so two traders cannot update it at the same time
        pos = s.scalars(select(Position).where(Position.PortfolioId == portfolio_id,
                                               Position.ContractId == contract_id).with_for_update()).first()
        check = pre_trade_risk_check(s, portfolio_id, contract_id, side, qty)

        if check.status == "NO_GREEKS":
            return {"status": "REJECTED", "message": check.message, "check": check}
        if check.status == "BLOCK":
            s.add(RiskAlert(LimitId=check.limit.LimitId, TradeId=None, AlertTime=now, Action="BLOCK",
                            Status="OPEN", Details=f"Blocked {side} {qty}: projected delta "
                                                   f"{check.projected_delta:,.0f} vs limit {float(check.limit.MaxValue):,.0f}"))
            return {"status": "BLOCKED", "message": check.message, "check": check}

        trade = Trade(PortfolioId=portfolio_id, ContractId=contract_id, TraderId=trader_id,
                      Side=side, Quantity=qty, Price=Decimal(str(price)), TradeTime=now)
        s.add(trade)
        s.flush()                                           # MySQL assigns TradeId here

        signed = qty if side == "BUY" else -qty
        if pos is None:
            s.add(Position(PortfolioId=portfolio_id, ContractId=contract_id, Quantity=signed,
                           AvgCost=Decimal(str(price)), LastUpdated=now))
        else:
            old_q, new_q = pos.Quantity, pos.Quantity + signed
            if old_q == 0 or (old_q > 0) != (new_q > 0) and new_q != 0:
                pos.AvgCost = Decimal(str(price))            # new or flipped position
            elif abs(new_q) > abs(old_q):                    # adding to the position: weighted average
                pos.AvgCost = (pos.AvgCost * abs(old_q) + Decimal(str(price)) * qty) / abs(new_q)
            pos.Quantity, pos.LastUpdated = new_q, now

        if check.status == "FLAG":
            s.add(RiskAlert(LimitId=check.limit.LimitId, TradeId=trade.TradeId, AlertTime=now, Action="FLAG",
                            Status="OPEN", Details=f"Trade {trade.TradeId}: projected delta "
                                                   f"{check.projected_delta:,.0f} vs limit {float(check.limit.MaxValue):,.0f}"))
        return {"status": "FLAGGED" if check.status == "FLAG" else "RECORDED",
                "trade_id": trade.TradeId, "message": check.message, "check": check}


def add_contract(s: Session, underlying_id: int, option_type: str, strike: float, expiry, delta: float) -> int:
    """UC2: list a new contract, with its first Greeks so it can be risk-checked."""
    with s.begin():
        c = OptionContract(UnderlyingId=underlying_id, OptionType=option_type,
                           StrikePrice=Decimal(str(strike)), ExpirationDate=expiry, Multiplier=100)
        s.add(c)
        s.flush()
        s.add(Greeks(ContractId=c.ContractId, CalcTime=datetime.now().replace(microsecond=0),
                     Delta=Decimal(str(delta)), Gamma=0, Vega=0, Theta=0))
        return c.ContractId


# ---------------------------------------------------------------------------
# UC6: holdings
# ---------------------------------------------------------------------------
def holdings(s: Session) -> pd.DataFrame:
    return pd.DataFrame(s.execute(select(v_current_holdings)).mappings().all())


def expiring_contracts(s: Session, as_of, days: int) -> pd.DataFrame:
    end = pd.Timestamp(as_of) + pd.Timedelta(days=days)
    rows = s.execute(select(v_current_holdings)
                     .where(v_current_holdings.c.ExpirationDate.between(as_of, end.date()))
                     .order_by(v_current_holdings.c.ExpirationDate)).mappings().all()
    return pd.DataFrame(rows)


def recent_trades(s: Session, portfolio_id: int, n: int = 20) -> pd.DataFrame:
    # Served by idx_trade_portfolio_time (PortfolioId, TradeTime)
    trades = s.scalars(select(Trade).where(Trade.PortfolioId == portfolio_id)
                       .order_by(Trade.TradeTime.desc()).limit(n)
                       .options(selectinload(Trade.contract))).all()
    return pd.DataFrame([{"TradeId": t.TradeId, "Time": t.TradeTime, "Contract": t.contract.label,
                          "Side": t.Side, "Qty": t.Quantity, "Price": float(t.Price)} for t in trades])


# ---------------------------------------------------------------------------
# UC3 / UC4: alerts and limits
# ---------------------------------------------------------------------------
def list_alerts(s: Session, status: str = "OPEN"):
    # selectinload: the limits, portfolios, trades and documents of ALL alerts are
    # fetched in a few extra queries in total, not one query per alert (N+1)
    q = (select(RiskAlert)
         .options(selectinload(RiskAlert.limit).selectinload(RiskLimit.portfolio),
                  selectinload(RiskAlert.trade).selectinload(Trade.contract),
                  selectinload(RiskAlert.document))
         .order_by(RiskAlert.AlertTime.desc()))
    if status != "ALL":
        q = q.where(RiskAlert.Status == status)          # idx_alert_status_time
    return s.scalars(q).all()


def resolve_alert(s: Session, alert_id: int, note: str):
    with s.begin():
        a = s.get(RiskAlert, alert_id)
        a.Status, a.ResolvedAt = "RESOLVED", datetime.now().replace(microsecond=0)
        if note:
            a.Details = ((a.Details or "") + f" | Resolution: {note}")[:500]


def set_limit(s: Session, portfolio_id: int, metric: str, value: float):
    """UC4: a NEW row with a new EffectiveDate; the old limit stays as history."""
    with s.begin():
        s.add(RiskLimit(PortfolioId=portfolio_id, Metric=metric, MaxValue=Decimal(str(value)),
                        EffectiveDate=datetime.now().replace(microsecond=0)))


def limits_table(s: Session) -> pd.DataFrame:
    rows = s.scalars(select(RiskLimit).options(selectinload(RiskLimit.portfolio))
                     .order_by(RiskLimit.PortfolioId, RiskLimit.Metric, RiskLimit.EffectiveDate.desc())).all()
    return pd.DataFrame([{"LimitId": r.LimitId, "Portfolio": r.portfolio.Name, "Metric": r.Metric,
                          "MaxValue": float(r.MaxValue), "EffectiveDate": r.EffectiveDate} for r in rows])


# ---------------------------------------------------------------------------
# ML insights stored in MySQL
# ---------------------------------------------------------------------------
def latest_run(s: Session) -> Optional[ModelRun]:
    return s.scalars(select(ModelRun).order_by(ModelRun.TrainedAt.desc(), ModelRun.RunId.desc()).limit(1)).first()


def list_runs(s: Session):
    return s.scalars(select(ModelRun).order_by(ModelRun.TrainedAt.desc())).all()


def call_weights(s: Session, run_id: int, ticker: Optional[str] = None) -> pd.DataFrame:
    """Long table: one row per call per topic, with ticker, date and label."""
    q = (select(Underlying.Ticker, Document.DocumentId, Document.DatePublished, Document.Title,
                CallTopicWeight.TopicNo, ModelTopic.Label, CallTopicWeight.Weight)
         .join(Document, Document.DocumentId == CallTopicWeight.DocumentId)
         .join(document_underlying, document_underlying.c.DocumentId == Document.DocumentId)
         .join(Underlying, Underlying.UnderlyingId == document_underlying.c.UnderlyingId)
         .join(ModelTopic, (ModelTopic.RunId == CallTopicWeight.RunId)
               & (ModelTopic.TopicNo == CallTopicWeight.TopicNo))
         .where(CallTopicWeight.RunId == run_id))
    if ticker:
        q = q.where(Underlying.Ticker == ticker)
    df = pd.DataFrame(s.execute(q).mappings().all())
    if not df.empty:
        df["Weight"] = df["Weight"].astype(float)
    return df


def detect_topic_shifts(s: Session, run_id: int, log=print) -> int:
    """Turns the model's output into OLTP data: for every stock the firm holds,
    compare its latest call with the previous call (both scored by the same run).
    If a topic's weight rose by more than the portfolio's TOPIC_SHIFT limit,
    insert a RISK_ALERT for the risk manager. Returns the number of new alerts."""
    df = call_weights(s, run_id)
    if df.empty:
        return 0
    # Which portfolios hold which stocks right now
    held = s.execute(select(Position.PortfolioId, Underlying.Ticker)
                     .join(OptionContract, OptionContract.ContractId == Position.ContractId)
                     .join(Underlying, Underlying.UnderlyingId == OptionContract.UnderlyingId)
                     .where(Position.Quantity != 0).distinct()).all()
    created = 0
    for portfolio_id, ticker in held:
        limit = current_limit(s, portfolio_id, "TOPIC_SHIFT")
        calls = (df[df.Ticker == ticker][["DocumentId", "DatePublished"]]
                 .drop_duplicates().sort_values("DatePublished"))
        if limit is None or len(calls) < 2:
            continue
        prev_id, last_id = calls.DocumentId.iloc[-2], calls.DocumentId.iloc[-1]
        w = df[df.Ticker == ticker].pivot_table(index="TopicNo", columns="DocumentId", values="Weight")
        labels = df.drop_duplicates("TopicNo").set_index("TopicNo")["Label"]
        change = (w[last_id] - w[prev_id]).sort_values(ascending=False)
        topic, rise = int(change.index[0]), float(change.iloc[0])
        if rise <= float(limit.MaxValue):
            log(f"{ticker}: largest rise {rise:+.1%} ({labels[topic]}) is within the limit")
            continue
        exists = s.scalars(select(RiskAlert).where(RiskAlert.LimitId == limit.LimitId,
                                                   RiskAlert.DocumentId == int(last_id))).first()
        if exists:
            log(f"{ticker}: alert for this call already exists (AlertId {exists.AlertId})")
            continue
        details = (f"{ticker} earnings call: '{labels[topic]}' rose from {w.loc[topic, prev_id]:.1%} to "
                   f"{w.loc[topic, last_id]:.1%} ({rise * 100:+.1f} pts) vs the previous call. Read the call "
                   f"before the next portfolio review.")
        s.add(RiskAlert(LimitId=limit.LimitId, TradeId=None, DocumentId=int(last_id),
                        AlertTime=datetime.now().replace(microsecond=0), Action="FLAG",
                        Status="OPEN", Details=details[:500]))
        created += 1
        log(f"{ticker}: TOPIC_SHIFT alert created ({labels[topic]}, {rise * 100:+.1f} pts)")
    s.commit()
    return created


# ---------------------------------------------------------------------------
# UC5: end-of-day processing
# ---------------------------------------------------------------------------
REFRESH_SQL = Path(__file__).resolve().parent / "sql" / "p3_refresh_summary.sql"
EOD_METRICS = ("DELTA", "VEGA", "MARKET_VALUE")


def refresh_daily_summary(s: Session) -> int:
    """Runs p3_refresh_summary.sql (TRUNCATE + INSERT ... SELECT) and returns the row count."""
    sql = re.sub(r"--[^\n]*", "", REFRESH_SQL.read_text(encoding="utf-8-sig"))
    for statement in (part.strip() for part in sql.split(";")):
        if statement and not statement.upper().startswith("USE "):
            s.execute(text(statement))
    s.commit()
    return s.scalar(text("SELECT COUNT(*) FROM STOCK_DAILY_SUMMARY"))


def _latest_per_contract(model, time_col, *cols):
    """Newest row per contract of GREEKS or OPTION_QUOTE (served by their primary keys)."""
    newest = (select(model.ContractId, func.max(time_col).label("t"))
              .group_by(model.ContractId).subquery())
    return (select(model.ContractId, *cols)
            .join(newest, (model.ContractId == newest.c.ContractId) & (time_col == newest.c.t))
            .subquery())


def run_end_of_day(s: Session, log=print) -> dict:
    """1. Refresh STOCK_DAILY_SUMMARY.
    2. For each portfolio, add up delta, vega and market value of all positions using the
       latest Greeks and the latest quote (mid price; average cost if there is no quote)
       and save the totals as one RISK_SNAPSHOT row.
    3. Compare the totals with the DELTA, VEGA and MARKET_VALUE limits and raise a FLAG
       alert (with no trade) if one is exceeded and no open end-of-day alert exists for it."""
    rows_summary = refresh_daily_summary(s)
    log(f"Daily summary refreshed: {rows_summary} rows")

    now = datetime.now().replace(microsecond=0)
    g = _latest_per_contract(Greeks, Greeks.CalcTime, Greeks.Delta, Greeks.Vega)
    q = _latest_per_contract(OptionQuote, OptionQuote.QuoteTime,
                             ((OptionQuote.Bid + OptionQuote.Ask) / 2).label("Mid"))
    rows = s.execute(
        select(Position.PortfolioId, Position.Quantity, Position.AvgCost,
               OptionContract.Multiplier, g.c.Delta, g.c.Vega, q.c.Mid)
        .join(OptionContract, OptionContract.ContractId == Position.ContractId)
        .join(g, g.c.ContractId == Position.ContractId, isouter=True)
        .join(q, q.c.ContractId == Position.ContractId, isouter=True)
        .where(Position.Quantity != 0)
    ).all()

    totals = {}
    for pid, qty, avg_cost, mult, delta, vega, mid in rows:
        t = totals.setdefault(pid, {"DELTA": 0.0, "VEGA": 0.0, "MARKET_VALUE": 0.0, "no_quote": 0})
        size = qty * mult
        t["DELTA"] += size * float(delta or 0)
        t["VEGA"] += size * float(vega or 0)
        if mid is None:
            t["no_quote"] += 1
        t["MARKET_VALUE"] += size * float(mid if mid is not None else avg_cost)

    alerts = 0
    for pid, t in totals.items():
        s.merge(RiskSnapshot(PortfolioId=pid, SnapshotTime=now,
                             TotDelta=Decimal(f"{t['DELTA']:.8f}"), TotVega=Decimal(f"{t['VEGA']:.8f}"),
                             MarketValue=Decimal(f"{t['MARKET_VALUE']:.6f}")))
        log(f"Portfolio {pid}: delta {t['DELTA']:,.0f}, vega {t['VEGA']:,.0f}, "
            f"market value {t['MARKET_VALUE']:,.0f}"
            + (f" ({t['no_quote']} position(s) valued at average cost: no quote)" if t["no_quote"] else ""))
        for metric in EOD_METRICS:
            limit = current_limit(s, pid, metric, now)
            if limit is None or abs(t[metric]) <= float(limit.MaxValue):
                continue
            open_alert = s.scalars(select(RiskAlert).where(
                RiskAlert.LimitId == limit.LimitId, RiskAlert.TradeId.is_(None),
                RiskAlert.DocumentId.is_(None), RiskAlert.Status == "OPEN")).first()
            if open_alert:
                log(f"   {metric} still above its limit (alert {open_alert.AlertId} is already open)")
                continue
            s.add(RiskAlert(LimitId=limit.LimitId, TradeId=None, DocumentId=None, AlertTime=now,
                            Action="FLAG", Status="OPEN",
                            Details=f"End of day: portfolio {metric} {t[metric]:,.0f} exceeds the "
                                    f"limit of {float(limit.MaxValue):,.0f}"))
            alerts += 1
            log(f"   {metric} {t[metric]:,.0f} exceeds the limit {float(limit.MaxValue):,.0f}: FLAG alert created")
    s.commit()
    return {"summary_rows": rows_summary, "snapshots": len(totals), "alerts": alerts}


def snapshot_history(s: Session, portfolio_id: int) -> pd.DataFrame:
    # Served by the primary key (PortfolioId, SnapshotTime)
    snaps = s.scalars(select(RiskSnapshot).where(RiskSnapshot.PortfolioId == portfolio_id)
                      .order_by(RiskSnapshot.SnapshotTime.desc()).limit(20)).all()
    return pd.DataFrame([{"SnapshotTime": r.SnapshotTime, "Total delta": round(float(r.TotDelta)),
                          "Total vega": round(float(r.TotVega)),
                          "Market value ($)": round(float(r.MarketValue), 2)} for r in snaps])
