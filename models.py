"""ORM layer (SQLAlchemy 2.0): one Python class per MySQL table.

The tables already exist (created by the SQL scripts), so the ORM only maps
them; it never creates or drops tables.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (Column, Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer,
                        Numeric, String, Table, create_engine)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

import config


class Base(DeclarativeBase):
    pass


class Trader(Base):
    __tablename__ = "TRADER"
    TraderId: Mapped[int] = mapped_column(Integer, primary_key=True)
    Name: Mapped[str] = mapped_column(String(100))
    Role: Mapped[str] = mapped_column(String(20))
    Email: Mapped[str] = mapped_column(String(255))


class Portfolio(Base):
    __tablename__ = "PORTFOLIO"
    PortfolioId: Mapped[int] = mapped_column(Integer, primary_key=True)
    Name: Mapped[str] = mapped_column(String(100))
    Strategy: Mapped[Optional[str]] = mapped_column(String(100))
    ManagerId: Mapped[int] = mapped_column(ForeignKey("TRADER.TraderId"))
    CreatedDate: Mapped[datetime] = mapped_column(DateTime)


class Underlying(Base):
    __tablename__ = "UNDERLYING"
    UnderlyingId: Mapped[int] = mapped_column(Integer, primary_key=True)
    Ticker: Mapped[str] = mapped_column(String(20))
    CompanyName: Mapped[str] = mapped_column(String(100))
    Sector: Mapped[Optional[str]] = mapped_column(String(100))


class OptionContract(Base):
    __tablename__ = "OPTION_CONTRACT"
    ContractId: Mapped[int] = mapped_column(Integer, primary_key=True)
    UnderlyingId: Mapped[int] = mapped_column(ForeignKey("UNDERLYING.UnderlyingId"))
    OptionType: Mapped[str] = mapped_column(String(4))
    StrikePrice: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    ExpirationDate: Mapped[date] = mapped_column(Date)
    Multiplier: Mapped[int] = mapped_column(Integer, default=100)
    underlying: Mapped[Underlying] = relationship(lazy="joined")   # always needed with a contract

    @property
    def label(self) -> str:
        return (f"{self.underlying.Ticker} {self.OptionType} {float(self.StrikePrice):g} "
                f"exp {self.ExpirationDate:%Y-%m-%d}")


class Greeks(Base):
    __tablename__ = "GREEKS"
    ContractId: Mapped[int] = mapped_column(ForeignKey("OPTION_CONTRACT.ContractId"), primary_key=True)
    CalcTime: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    Delta: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    Gamma: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    Vega: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    Theta: Mapped[Decimal] = mapped_column(Numeric(18, 6))


class OptionQuote(Base):
    __tablename__ = "OPTION_QUOTE"
    ContractId: Mapped[int] = mapped_column(ForeignKey("OPTION_CONTRACT.ContractId"), primary_key=True)
    QuoteTime: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    Bid: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    Ask: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    ImpliedVol: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 6))


class RiskSnapshot(Base):
    __tablename__ = "RISK_SNAPSHOT"
    PortfolioId: Mapped[int] = mapped_column(ForeignKey("PORTFOLIO.PortfolioId"), primary_key=True)
    SnapshotTime: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    TotDelta: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    TotVega: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    MarketValue: Mapped[Decimal] = mapped_column(Numeric(20, 6))


class Trade(Base):
    __tablename__ = "TRADE"
    TradeId: Mapped[int] = mapped_column(Integer, primary_key=True)
    PortfolioId: Mapped[int] = mapped_column(ForeignKey("PORTFOLIO.PortfolioId"))
    ContractId: Mapped[int] = mapped_column(ForeignKey("OPTION_CONTRACT.ContractId"))
    TraderId: Mapped[int] = mapped_column(ForeignKey("TRADER.TraderId"))
    Side: Mapped[str] = mapped_column(String(4))
    Quantity: Mapped[int] = mapped_column(Integer)
    Price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    TradeTime: Mapped[datetime] = mapped_column(DateTime)
    contract: Mapped[OptionContract] = relationship()


class Position(Base):
    __tablename__ = "POSITION"
    __table_args__ = {"quote": True}          # POSITION is a MySQL keyword -> always `POSITION`
    PortfolioId: Mapped[int] = mapped_column(ForeignKey("PORTFOLIO.PortfolioId"), primary_key=True)
    ContractId: Mapped[int] = mapped_column(ForeignKey("OPTION_CONTRACT.ContractId"), primary_key=True)
    Quantity: Mapped[int] = mapped_column(Integer)
    AvgCost: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    LastUpdated: Mapped[datetime] = mapped_column(DateTime)
    contract: Mapped[OptionContract] = relationship()


class RiskLimit(Base):
    __tablename__ = "RISK_LIMIT"
    LimitId: Mapped[int] = mapped_column(Integer, primary_key=True)
    PortfolioId: Mapped[int] = mapped_column(ForeignKey("PORTFOLIO.PortfolioId"))
    Metric: Mapped[str] = mapped_column(String(20))
    MaxValue: Mapped[Decimal] = mapped_column("MaxValue", Numeric(20, 6), quote=True)  # reserved word
    EffectiveDate: Mapped[datetime] = mapped_column(DateTime)
    portfolio: Mapped[Portfolio] = relationship()


class RiskAlert(Base):
    __tablename__ = "RISK_ALERT"
    AlertId: Mapped[int] = mapped_column(Integer, primary_key=True)
    LimitId: Mapped[int] = mapped_column(ForeignKey("RISK_LIMIT.LimitId"))
    TradeId: Mapped[Optional[int]] = mapped_column(ForeignKey("TRADE.TradeId"))
    DocumentId: Mapped[Optional[int]] = mapped_column(ForeignKey("DOCUMENT.DocumentId"))
    AlertTime: Mapped[datetime] = mapped_column(DateTime)
    Action: Mapped[str] = mapped_column(String(5))
    Status: Mapped[str] = mapped_column(String(10), default="OPEN")
    Details: Mapped[Optional[str]] = mapped_column(String(500))
    ResolvedAt: Mapped[Optional[datetime]] = mapped_column(DateTime)
    limit: Mapped[RiskLimit] = relationship()
    trade: Mapped[Optional[Trade]] = relationship()
    document: Mapped[Optional["Document"]] = relationship()


class DataAsset(Base):
    __tablename__ = "DATA_ASSET"
    AssetId: Mapped[int] = mapped_column(Integer, primary_key=True)
    S3URI: Mapped[str] = mapped_column(String(700))
    FileName: Mapped[str] = mapped_column(String(255))
    DataType: Mapped[str] = mapped_column(String(30))
    FileFormat: Mapped[str] = mapped_column(String(10))
    AssetStage: Mapped[str] = mapped_column(String(10), default="RAW")
    Source: Mapped[Optional[str]] = mapped_column(String(150))
    DateCollected: Mapped[datetime] = mapped_column(DateTime)


document_underlying = Table(
    "DOCUMENT_UNDERLYING", Base.metadata,
    Column("DocumentId", ForeignKey("DOCUMENT.DocumentId"), primary_key=True),
    Column("UnderlyingId", ForeignKey("UNDERLYING.UnderlyingId"), primary_key=True),
)

document_output = Table(
    "DOCUMENT_OUTPUT", Base.metadata,
    Column("DocumentId", ForeignKey("DOCUMENT.DocumentId"), primary_key=True),
    Column("OutputAssetId", ForeignKey("DATA_ASSET.AssetId"), primary_key=True),
)


class Document(Base):
    __tablename__ = "DOCUMENT"
    DocumentId: Mapped[int] = mapped_column(Integer, primary_key=True)
    AssetId: Mapped[int] = mapped_column(ForeignKey("DATA_ASSET.AssetId"))
    SourceRecordId: Mapped[Optional[str]] = mapped_column(String(100))
    Title: Mapped[str] = mapped_column(String(500))
    DatePublished: Mapped[datetime] = mapped_column(DateTime)
    SourceURL: Mapped[Optional[str]] = mapped_column(String(1024))
    asset: Mapped[DataAsset] = relationship()
    underlyings: Mapped[List[Underlying]] = relationship(secondary=document_underlying)


class ModelRun(Base):
    __tablename__ = "MODEL_RUN"
    RunId: Mapped[int] = mapped_column(Integer, primary_key=True)
    RunName: Mapped[str] = mapped_column(String(50))
    Algorithm: Mapped[str] = mapped_column(String(100))
    NumTopics: Mapped[int] = mapped_column(Integer)
    NumCalls: Mapped[int] = mapped_column(Integer)
    TrainedAt: Mapped[datetime] = mapped_column(DateTime)
    OutputAssetId: Mapped[Optional[int]] = mapped_column(ForeignKey("DATA_ASSET.AssetId"))
    topics: Mapped[List["ModelTopic"]] = relationship(order_by="ModelTopic.TopicNo")


class ModelTopic(Base):
    __tablename__ = "MODEL_TOPIC"
    RunId: Mapped[int] = mapped_column(ForeignKey("MODEL_RUN.RunId"), primary_key=True)
    TopicNo: Mapped[int] = mapped_column(Integer, primary_key=True)
    Label: Mapped[str] = mapped_column(String(100))
    TopTerms: Mapped[Optional[str]] = mapped_column(String(500))


class CallTopicWeight(Base):
    __tablename__ = "CALL_TOPIC_WEIGHT"
    __table_args__ = (ForeignKeyConstraint(["RunId", "TopicNo"],
                                           ["MODEL_TOPIC.RunId", "MODEL_TOPIC.TopicNo"]),)
    RunId: Mapped[int] = mapped_column(Integer, primary_key=True)
    DocumentId: Mapped[int] = mapped_column(ForeignKey("DOCUMENT.DocumentId"), primary_key=True)
    TopicNo: Mapped[int] = mapped_column(Integer, primary_key=True)
    Weight: Mapped[Decimal] = mapped_column(Numeric(8, 6))


# The Part 3 view, mapped read-only as a plain table
v_current_holdings = Table(
    "v_current_holdings", Base.metadata,
    Column("Portfolio", String(100)), Column("Ticker", String(20)),
    Column("OptionType", String(4)), Column("StrikePrice", Numeric(18, 6)),
    Column("ExpirationDate", Date), Column("Quantity", Integer),
    Column("AvgCost", Numeric(18, 6)), Column("LastUpdated", DateTime),
)

# One connection pool for the whole app. pool_pre_ping avoids "MySQL server has
# gone away" errors after the laptop sleeps.
engine = create_engine(config.DB_URL, echo=config.SQL_ECHO, pool_pre_ping=True, pool_recycle=3600)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
