-- =====================================================================
-- p4_schema_update.sql  (Project Part 4)
-- Run ONCE on the existing options_trading database (after the Part 3 scripts).
--
-- What it adds:
--   1. RISK_LIMIT: new metric TOPIC_SHIFT (how big a jump in an earnings-call
--      topic should raise an alert, e.g. 0.10 = 10 percentage points)
--   2. RISK_ALERT: Status (OPEN/RESOLVED), Details text, ResolvedAt, and an
--      optional DocumentId (the earnings call that caused a TOPIC_SHIFT alert)
--   3. Three new tables that hold the machine learning results INSIDE MySQL:
--        MODEL_RUN          one row per training run of the topic model
--        MODEL_TOPIC        the topics of each run (label + top terms)
--        CALL_TOPIC_WEIGHT  topic weight of every call, per run
--   4. Test data: three more option contracts, Greeks, positions and a
--      TOPIC_SHIFT limit, so every page of the web app has something to show.
-- =====================================================================

USE options_trading;

-- ---------------------------------------------------------------------
-- 1. New risk metric
-- ---------------------------------------------------------------------
ALTER TABLE RISK_LIMIT DROP CHECK chk_limit_metric;
ALTER TABLE RISK_LIMIT ADD CONSTRAINT chk_limit_metric
    CHECK (Metric IN ('DELTA', 'GAMMA', 'VEGA', 'THETA', 'MARKET_VALUE', 'TOPIC_SHIFT'));

-- ---------------------------------------------------------------------
-- 2. Alerts can now be resolved, explain themselves, and point to a call
-- ---------------------------------------------------------------------
ALTER TABLE RISK_ALERT
    ADD COLUMN DocumentId INT          NULL AFTER TradeId,
    ADD COLUMN Status     VARCHAR(10)  NOT NULL DEFAULT 'OPEN',
    ADD COLUMN Details    VARCHAR(500) NULL,
    ADD COLUMN ResolvedAt DATETIME     NULL;
ALTER TABLE RISK_ALERT
    ADD CONSTRAINT fk_alert_document FOREIGN KEY (DocumentId)
        REFERENCES DOCUMENT (DocumentId) ON DELETE RESTRICT,
    ADD CONSTRAINT chk_alert_status CHECK (Status IN ('OPEN', 'RESOLVED')),
    ADD INDEX idx_alert_status_time (Status, AlertTime);      -- "open alerts, newest first"

-- ---------------------------------------------------------------------
-- 3. Machine learning results stored in the OLTP database
-- ---------------------------------------------------------------------
CREATE TABLE MODEL_RUN (
    RunId          INT AUTO_INCREMENT PRIMARY KEY,
    RunName        VARCHAR(50)  NOT NULL,                     -- same name as the S3 folder, e.g. nmf12_v1
    Algorithm      VARCHAR(100) NOT NULL,
    NumTopics      INT          NOT NULL,
    NumCalls       INT          NOT NULL,
    TrainedAt      DATETIME     NOT NULL,
    OutputAssetId  INT          NULL,                         -- the DERIVED results file in S3 (lineage)
    CONSTRAINT uq_run_name UNIQUE (RunName),
    CONSTRAINT fk_run_asset FOREIGN KEY (OutputAssetId)
        REFERENCES DATA_ASSET (AssetId) ON DELETE RESTRICT,
    CONSTRAINT chk_run_topics CHECK (NumTopics > 0),
    INDEX idx_run_trained (TrainedAt)                         -- "the latest run"
);

CREATE TABLE MODEL_TOPIC (
    RunId     INT          NOT NULL,
    TopicNo   INT          NOT NULL,
    Label     VARCHAR(100) NOT NULL,
    TopTerms  VARCHAR(500) NULL,
    PRIMARY KEY (RunId, TopicNo),
    CONSTRAINT fk_topic_run FOREIGN KEY (RunId)
        REFERENCES MODEL_RUN (RunId) ON DELETE CASCADE
);

CREATE TABLE CALL_TOPIC_WEIGHT (
    RunId       INT          NOT NULL,
    DocumentId  INT          NOT NULL,
    TopicNo     INT          NOT NULL,
    Weight      DECIMAL(8,6) NOT NULL,                        -- 0 to 1 (share of the call's Q&A)
    PRIMARY KEY (RunId, DocumentId, TopicNo),                 -- clusters one run's results together
    INDEX idx_ctw_document (DocumentId),
    CONSTRAINT fk_ctw_topic FOREIGN KEY (RunId, TopicNo)
        REFERENCES MODEL_TOPIC (RunId, TopicNo) ON DELETE CASCADE,
    CONSTRAINT fk_ctw_document FOREIGN KEY (DocumentId)
        REFERENCES DOCUMENT (DocumentId) ON DELETE CASCADE,
    CONSTRAINT chk_ctw_weight CHECK (Weight >= 0 AND Weight <= 1)
);

-- ---------------------------------------------------------------------
-- 4. Test data for the web app (made-up values, like in Part 3)
-- ---------------------------------------------------------------------
INSERT INTO OPTION_CONTRACT (UnderlyingId, OptionType, StrikePrice, ExpirationDate, Multiplier) VALUES
    (2, 'PUT',  50.000000,  '2016-06-17', 100),   -- MSFT
    (3, 'CALL', 650.000000, '2016-06-17', 100),   -- AMZN
    (4, 'CALL', 40.000000,  '2016-06-17', 100);   -- NVDA

INSERT INTO GREEKS (ContractId, CalcTime, Delta, Gamma, Vega, Theta) VALUES
    (1, '2016-04-27 16:00:00',  0.550000, 0.040000, 0.120000, -0.030000),
    (2, '2016-04-27 16:00:00', -0.400000, 0.050000, 0.080000, -0.020000),
    (3, '2016-04-27 16:00:00',  0.450000, 0.010000, 0.900000, -0.250000),
    (4, '2016-04-27 16:00:00',  0.600000, 0.060000, 0.050000, -0.015000);

INSERT INTO `POSITION` (PortfolioId, ContractId, Quantity, AvgCost, LastUpdated) VALUES
    (1, 2, 5,  1.800000,  '2016-04-27 11:00:00'),
    (1, 3, 3,  22.000000, '2016-04-27 11:30:00'),
    (1, 4, 10, 1.200000,  '2016-04-27 12:00:00');

INSERT INTO RISK_LIMIT (PortfolioId, Metric, `MaxValue`, EffectiveDate) VALUES
    (1, 'TOPIC_SHIFT', 0.100000, '2016-01-04 09:00:00');  -- alert if a topic rises > 10 points

-- Check: the five new/changed objects
SELECT * FROM MODEL_RUN;
SELECT * FROM v_current_holdings;
SELECT * FROM RISK_LIMIT;
