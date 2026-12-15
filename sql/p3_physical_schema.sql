

DROP DATABASE IF EXISTS options_trading;
CREATE DATABASE options_trading;
USE options_trading;

-- ---------------------------------------------------------------------
-- 1. People and portfolios
-- ---------------------------------------------------------------------

CREATE TABLE TRADER (
    TraderId  INT AUTO_INCREMENT PRIMARY KEY,
    Name      VARCHAR(100) NOT NULL,
    Role      VARCHAR(20)  NOT NULL,
    Email     VARCHAR(255) NOT NULL,
    CONSTRAINT uq_trader_email UNIQUE (Email),
    CONSTRAINT chk_trader_role CHECK (Role IN ('TRADER', 'RISK_MANAGER'))
);

CREATE TABLE PORTFOLIO (
    PortfolioId  INT AUTO_INCREMENT PRIMARY KEY,
    Name         VARCHAR(100) NOT NULL,
    Strategy     VARCHAR(100),
    ManagerId    INT      NOT NULL,
    CreatedDate  DATETIME NOT NULL,
    CONSTRAINT uq_portfolio_name UNIQUE (Name),
    CONSTRAINT fk_portfolio_manager FOREIGN KEY (ManagerId)
        REFERENCES TRADER (TraderId) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- 2. Tradable instruments
-- ---------------------------------------------------------------------

CREATE TABLE UNDERLYING (
    UnderlyingId  INT AUTO_INCREMENT PRIMARY KEY,
    Ticker        VARCHAR(20)  NOT NULL,
    CompanyName   VARCHAR(100) NOT NULL,
    Sector        VARCHAR(100),
    CONSTRAINT uq_underlying_ticker UNIQUE (Ticker)
);

CREATE TABLE OPTION_CONTRACT (
    ContractId      INT AUTO_INCREMENT PRIMARY KEY,
    UnderlyingId    INT           NOT NULL,
    OptionType      VARCHAR(4)    NOT NULL,
    StrikePrice     DECIMAL(18,6) NOT NULL,
    ExpirationDate  DATE          NOT NULL,
    Multiplier      INT           NOT NULL DEFAULT 100,
    CONSTRAINT uq_contract UNIQUE (UnderlyingId, OptionType, StrikePrice, ExpirationDate),
    CONSTRAINT fk_contract_underlying FOREIGN KEY (UnderlyingId)
        REFERENCES UNDERLYING (UnderlyingId) ON DELETE RESTRICT,
    CONSTRAINT chk_contract_type       CHECK (OptionType IN ('CALL', 'PUT')),
    CONSTRAINT chk_contract_strike     CHECK (StrikePrice > 0),
    CONSTRAINT chk_contract_multiplier CHECK (Multiplier > 0),
    INDEX idx_contract_expiration (ExpirationDate)          -- "contracts expiring soon"
);

-- ---------------------------------------------------------------------
-- 3. Market data (history tables: composite primary keys = clustering)
-- ---------------------------------------------------------------------

CREATE TABLE STOCK_PRICE (
    UnderlyingId  INT           NOT NULL,
    PriceDate     DATE          NOT NULL,
    OpenPrice     DECIMAL(18,6) NOT NULL,
    ClosePrice    DECIMAL(18,6) NOT NULL,
    Volume        BIGINT        NOT NULL,
    PRIMARY KEY (UnderlyingId, PriceDate),                  -- clusters each stock's history together
    CONSTRAINT fk_price_underlying FOREIGN KEY (UnderlyingId)
        REFERENCES UNDERLYING (UnderlyingId) ON DELETE RESTRICT,
    CONSTRAINT chk_price_values CHECK (OpenPrice >= 0 AND ClosePrice >= 0 AND Volume >= 0),
    INDEX idx_price_date (PriceDate)                         -- "all stocks on a given day"
);

CREATE TABLE OPTION_QUOTE (
    ContractId  INT           NOT NULL,
    QuoteTime   DATETIME      NOT NULL,
    Bid         DECIMAL(18,6) NOT NULL,
    Ask         DECIMAL(18,6) NOT NULL,
    ImpliedVol  DECIMAL(10,6),
    PRIMARY KEY (ContractId, QuoteTime),
    CONSTRAINT fk_quote_contract FOREIGN KEY (ContractId)
        REFERENCES OPTION_CONTRACT (ContractId) ON DELETE RESTRICT,
    CONSTRAINT chk_quote_values CHECK (Bid >= 0 AND Ask >= Bid),
    CONSTRAINT chk_quote_vol    CHECK (ImpliedVol IS NULL OR ImpliedVol >= 0)
);

CREATE TABLE GREEKS (
    ContractId  INT           NOT NULL,
    CalcTime    DATETIME      NOT NULL,
    Delta       DECIMAL(18,6) NOT NULL,
    Gamma       DECIMAL(18,6) NOT NULL,
    Vega        DECIMAL(18,6) NOT NULL,
    Theta       DECIMAL(18,6) NOT NULL,
    PRIMARY KEY (ContractId, CalcTime),
    CONSTRAINT fk_greeks_contract FOREIGN KEY (ContractId)
        REFERENCES OPTION_CONTRACT (ContractId) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- 4. Daily activity
-- ---------------------------------------------------------------------

CREATE TABLE TRADE (
    TradeId      INT AUTO_INCREMENT PRIMARY KEY,
    PortfolioId  INT           NOT NULL,
    ContractId   INT           NOT NULL,
    TraderId     INT           NOT NULL,
    Side         VARCHAR(4)    NOT NULL,
    Quantity     INT           NOT NULL,
    Price        DECIMAL(18,6) NOT NULL,
    TradeTime    DATETIME      NOT NULL,
    CONSTRAINT fk_trade_portfolio FOREIGN KEY (PortfolioId)
        REFERENCES PORTFOLIO (PortfolioId) ON DELETE RESTRICT,
    CONSTRAINT fk_trade_contract  FOREIGN KEY (ContractId)
        REFERENCES OPTION_CONTRACT (ContractId) ON DELETE RESTRICT,
    CONSTRAINT fk_trade_trader    FOREIGN KEY (TraderId)
        REFERENCES TRADER (TraderId) ON DELETE RESTRICT,
    CONSTRAINT chk_trade_side     CHECK (Side IN ('BUY', 'SELL')),
    CONSTRAINT chk_trade_quantity CHECK (Quantity > 0),
    CONSTRAINT chk_trade_price    CHECK (Price >= 0),
    INDEX idx_trade_portfolio_time (PortfolioId, TradeTime)  -- "a portfolio's trades, newest first"
);

CREATE TABLE `POSITION` (
    PortfolioId  INT           NOT NULL,
    ContractId   INT           NOT NULL,
    Quantity     INT           NOT NULL,
    AvgCost      DECIMAL(18,6) NOT NULL,
    LastUpdated  DATETIME      NOT NULL,
    PRIMARY KEY (PortfolioId, ContractId),
    CONSTRAINT fk_position_portfolio FOREIGN KEY (PortfolioId)
        REFERENCES PORTFOLIO (PortfolioId) ON DELETE RESTRICT,
    CONSTRAINT fk_position_contract  FOREIGN KEY (ContractId)
        REFERENCES OPTION_CONTRACT (ContractId) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- 5. Risk
-- ---------------------------------------------------------------------

CREATE TABLE RISK_LIMIT (
    LimitId        INT AUTO_INCREMENT PRIMARY KEY,
    PortfolioId    INT           NOT NULL,
    Metric         VARCHAR(20)   NOT NULL,
    `MaxValue`     DECIMAL(20,6) NOT NULL,                  -- backticks: MAXVALUE is a reserved word in MySQL
    EffectiveDate  DATETIME      NOT NULL,
    CONSTRAINT uq_limit UNIQUE (PortfolioId, Metric, EffectiveDate),
    CONSTRAINT fk_limit_portfolio FOREIGN KEY (PortfolioId)
        REFERENCES PORTFOLIO (PortfolioId) ON DELETE RESTRICT,
    CONSTRAINT chk_limit_metric CHECK (Metric IN ('DELTA', 'GAMMA', 'VEGA', 'THETA', 'MARKET_VALUE')),
    CONSTRAINT chk_limit_value  CHECK (`MaxValue` > 0)
);

CREATE TABLE RISK_SNAPSHOT (
    PortfolioId   INT           NOT NULL,
    SnapshotTime  DATETIME      NOT NULL,
    TotDelta      DECIMAL(20,8) NOT NULL,
    TotVega       DECIMAL(20,8) NOT NULL,
    MarketValue   DECIMAL(20,6) NOT NULL,
    PRIMARY KEY (PortfolioId, SnapshotTime),                -- clusters each portfolio's history together
    CONSTRAINT fk_snapshot_portfolio FOREIGN KEY (PortfolioId)
        REFERENCES PORTFOLIO (PortfolioId) ON DELETE RESTRICT
);

CREATE TABLE RISK_ALERT (
    AlertId    INT AUTO_INCREMENT PRIMARY KEY,
    LimitId    INT        NOT NULL,
    TradeId    INT        NULL,                             -- empty when a market move caused the alert
    AlertTime  DATETIME   NOT NULL,
    Action     VARCHAR(5) NOT NULL,
    CONSTRAINT fk_alert_limit FOREIGN KEY (LimitId)
        REFERENCES RISK_LIMIT (LimitId) ON DELETE RESTRICT,
    CONSTRAINT fk_alert_trade FOREIGN KEY (TradeId)
        REFERENCES TRADE (TradeId) ON DELETE RESTRICT,
    CONSTRAINT chk_alert_action CHECK (Action IN ('FLAG', 'BLOCK')),
    INDEX idx_alert_time (AlertTime)                         -- "today's alerts"
);

-- ---------------------------------------------------------------------
-- 6. Data lake catalog (links to files in AWS S3)
-- ---------------------------------------------------------------------

CREATE TABLE DATA_ASSET (
    AssetId        INT AUTO_INCREMENT PRIMARY KEY,
    S3URI          VARCHAR(700) NOT NULL,                   -- 700, not 1024: MySQL index limit (3072 bytes / 4 bytes per char)
    FileName       VARCHAR(255) NOT NULL,
    DataType       VARCHAR(30)  NOT NULL,
    FileFormat     VARCHAR(10)  NOT NULL,
    Source         VARCHAR(150),
    DateCollected  DATETIME     NOT NULL,
    CONSTRAINT uq_asset_s3uri UNIQUE (S3URI),
    CONSTRAINT chk_asset_type   CHECK (DataType IN ('STOCK_PRICES', 'TRANSCRIPT', 'NEWS', 'SOCIAL')),
    CONSTRAINT chk_asset_format CHECK (FileFormat IN ('CSV', 'TXT')),
    INDEX idx_asset_type (DataType)
);

CREATE TABLE DOCUMENT (
    DocumentId      INT AUTO_INCREMENT PRIMARY KEY,
    AssetId         INT           NOT NULL,
    SourceRecordId  VARCHAR(100),
    Title           VARCHAR(500)  NOT NULL,
    DatePublished   DATETIME      NOT NULL,
    SourceURL       VARCHAR(1024),
    CONSTRAINT uq_document_record UNIQUE (AssetId, SourceRecordId),   -- same headline/post never catalogued twice
    CONSTRAINT fk_document_asset FOREIGN KEY (AssetId)
        REFERENCES DATA_ASSET (AssetId) ON DELETE RESTRICT,
    INDEX idx_document_published (DatePublished)                       -- "documents in a date range"
);

CREATE TABLE DOCUMENT_UNDERLYING (
    DocumentId    INT NOT NULL,
    UnderlyingId  INT NOT NULL,
    PRIMARY KEY (DocumentId, UnderlyingId),
    INDEX idx_docund_underlying (UnderlyingId, DocumentId),           -- "all documents about a stock"
    CONSTRAINT fk_docund_document   FOREIGN KEY (DocumentId)
        REFERENCES DOCUMENT (DocumentId) ON DELETE CASCADE,
    CONSTRAINT fk_docund_underlying FOREIGN KEY (UnderlyingId)
        REFERENCES UNDERLYING (UnderlyingId) ON DELETE RESTRICT
);

-- ---------------------------------------------------------------------
-- 7. Selective materialization
-- ---------------------------------------------------------------------

-- 7a. A normal (NOT materialized) view: always current, cheap to compute.
CREATE VIEW v_current_holdings AS
SELECT pf.Name           AS Portfolio,
       u.Ticker,
       c.OptionType,
       c.StrikePrice,
       c.ExpirationDate,
       pos.Quantity,
       pos.AvgCost,
       pos.LastUpdated
FROM `POSITION` pos
JOIN PORTFOLIO       pf ON pf.PortfolioId = pos.PortfolioId
JOIN OPTION_CONTRACT c  ON c.ContractId   = pos.ContractId
JOIN UNDERLYING      u  ON u.UnderlyingId = c.UnderlyingId
WHERE pos.Quantity <> 0;

-- 7b. A MATERIALIZED summary table: one row per stock per trading day,
--     combining prices with how much was written about the stock that day.
--     Stored (not a view) because it joins 4 tables and aggregates millions of
--     documents; refreshed in a batch (see p3_refresh_summary.sql).
--     Partitioned by year (RANGE COLUMNS). It has no foreign keys because
--     MySQL does not allow foreign keys on partitioned InnoDB tables;
--     its rows are always rebuilt from tables that do enforce them.
CREATE TABLE STOCK_DAILY_SUMMARY (
    UnderlyingId     INT           NOT NULL,
    SummaryDate      DATE          NOT NULL,
    ClosePrice       DECIMAL(18,6) NOT NULL,
    DailyReturn      DECIMAL(12,8),                         -- empty on a stock's first day
    NewsCount        INT           NOT NULL DEFAULT 0,
    SocialCount      INT           NOT NULL DEFAULT 0,
    TranscriptCount  INT           NOT NULL DEFAULT 0,
    RefreshedAt      DATETIME      NOT NULL,
    PRIMARY KEY (UnderlyingId, SummaryDate)
)
PARTITION BY RANGE COLUMNS (SummaryDate) (
    PARTITION p_before_2016 VALUES LESS THAN ('2016-01-01'),
    PARTITION p2016         VALUES LESS THAN ('2017-01-01'),
    PARTITION p2017         VALUES LESS THAN ('2018-01-01'),
    PARTITION p2018         VALUES LESS THAN ('2019-01-01'),
    PARTITION p2019         VALUES LESS THAN ('2020-01-01'),
    PARTITION p2020         VALUES LESS THAN ('2021-01-01'),
    PARTITION p_future      VALUES LESS THAN (MAXVALUE)
);