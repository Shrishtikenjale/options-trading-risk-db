-- =====================================================================
-- Small TEST data set + test queries that show the physical design working.
-- Prices, trades and limits below are made-up TEST values, not market data.
-- S3 addresses point to files in the team's real data lake bucket.
-- =====================================================================

USE options_trading;

-- People, portfolio, stocks
INSERT INTO TRADER (Name, Role, Email) VALUES
    ('Test Trader',  'TRADER',       'trader@example.com'),
    ('Test Manager', 'RISK_MANAGER', 'manager@example.com');

INSERT INTO PORTFOLIO (Name, Strategy, ManagerId, CreatedDate) VALUES
    ('Tech Volatility', 'volatility', 2, '2016-01-04 09:00:00');

INSERT INTO UNDERLYING (Ticker, CompanyName, Sector) VALUES
    ('AAPL', 'Apple Inc.',            'Technology'),
    ('MSFT', 'Microsoft Corporation', 'Technology'),
    ('AMZN', 'Amazon.com Inc.',       'Consumer Discretionary'),
    ('NVDA', 'NVIDIA Corporation',    'Technology');

-- Option contract, trade, position, limit (test values)
INSERT INTO OPTION_CONTRACT (UnderlyingId, OptionType, StrikePrice, ExpirationDate, Multiplier) VALUES
    (1, 'CALL', 100.000000, '2016-06-17', 100);

INSERT INTO TRADE (PortfolioId, ContractId, TraderId, Side, Quantity, Price, TradeTime) VALUES
    (1, 1, 1, 'BUY', 10, 2.500000, '2016-04-27 10:30:00');

INSERT INTO `POSITION` (PortfolioId, ContractId, Quantity, AvgCost, LastUpdated) VALUES
    (1, 1, 10, 2.500000, '2016-04-27 10:30:00');

INSERT INTO RISK_LIMIT (PortfolioId, Metric, `MaxValue`, EffectiveDate) VALUES
    (1, 'DELTA', 5000.000000, '2016-01-04 09:00:00');

-- Stock prices (TEST values)
INSERT INTO STOCK_PRICE (UnderlyingId, PriceDate, OpenPrice, ClosePrice, Volume) VALUES
    (1, '2016-04-25', 100.00, 101.00, 1000000),
    (1, '2016-04-26', 101.00, 102.00, 1200000),
    (1, '2016-04-27', 98.00,  96.00,  2500000),
    (1, '2016-04-28', 96.00,  95.00,  1800000);

-- Data lake catalog: real files in the S3 bucket
INSERT INTO DATA_ASSET (S3URI, FileName, DataType, FileFormat, Source, DateCollected) VALUES
    ('s3://nyu-options-risk-datalake-2026-157824576898-us-east-2-an/raw/transcripts/AAPL/2016-Apr-26-AAPL.txt',
     '2016-Apr-26-AAPL.txt', 'TRANSCRIPT', 'TXT', 'Hugging Face (jlh-ibm/earnings_call)', '2026-11-16 15:51:37'),
    ('s3://nyu-options-risk-datalake-2026-157824576898-us-east-2-an/raw/news/raw_partner_headlines.csv',
     'raw_partner_headlines.csv', 'NEWS', 'CSV', 'Kaggle (Daily Financial News for 6000+ Stocks)', '2026-11-16 15:55:59'),
    ('s3://nyu-options-risk-datalake-2026-157824576898-us-east-2-an/raw/social/reddit_wsb.csv',
     'reddit_wsb.csv', 'SOCIAL', 'CSV', 'Kaggle (Reddit WallStreetBets Posts)', '2026-11-16 15:55:09'),
    ('s3://nyu-options-risk-datalake-2026-157824576898-us-east-2-an/raw/stock_prices/AAPL.csv',
     'AAPL.csv', 'STOCK_PRICES', 'CSV', 'Hugging Face (jlh-ibm/earnings_call)', '2026-11-16 15:54:18');

-- Documents inside those files (titles are test examples)
INSERT INTO DOCUMENT (AssetId, SourceRecordId, Title, DatePublished, SourceURL) VALUES
    (1, NULL,       'Apple Q2 2016 earnings call',            '2016-04-26 17:00:00', NULL),
    (2, 'row-1001', 'Test headline about Apple',              '2016-04-27 08:00:00', NULL),
    (2, 'row-1002', 'Test headline about Apple and Microsoft','2016-04-27 09:15:00', NULL);

INSERT INTO DOCUMENT_UNDERLYING (DocumentId, UnderlyingId) VALUES
    (1, 1),
    (2, 1),
    (3, 1),
    (3, 2);

-- ---------------------------------------------------------------------
-- TESTS (screenshot the results for the report)
-- ---------------------------------------------------------------------

-- Test 1: the constraints reject bad data (this line should FAIL with a CHECK error)
-- INSERT INTO TRADE (PortfolioId, ContractId, TraderId, Side, Quantity, Price, TradeTime)
--     VALUES (1, 1, 1, 'HOLD', 10, 2.5, NOW());

-- Test 2: the view of current holdings
SELECT * FROM v_current_holdings;

-- Test 3: refresh the materialized summary (same statements as p3_refresh_summary.sql)
TRUNCATE TABLE STOCK_DAILY_SUMMARY;
INSERT INTO STOCK_DAILY_SUMMARY
    (UnderlyingId, SummaryDate, ClosePrice, DailyReturn,
     NewsCount, SocialCount, TranscriptCount, RefreshedAt)
SELECT p.UnderlyingId, p.PriceDate, p.ClosePrice,
       p.ClosePrice / LAG(p.ClosePrice) OVER (PARTITION BY p.UnderlyingId ORDER BY p.PriceDate) - 1,
       COALESCE(d.NewsCount, 0), COALESCE(d.SocialCount, 0), COALESCE(d.TranscriptCount, 0), NOW()
FROM STOCK_PRICE p
LEFT JOIN (
    SELECT du.UnderlyingId, DATE(doc.DatePublished) AS PubDate,
           SUM(a.DataType = 'NEWS') AS NewsCount,
           SUM(a.DataType = 'SOCIAL') AS SocialCount,
           SUM(a.DataType = 'TRANSCRIPT') AS TranscriptCount
    FROM DOCUMENT_UNDERLYING du
    JOIN DOCUMENT doc ON doc.DocumentId = du.DocumentId
    JOIN DATA_ASSET a ON a.AssetId = doc.AssetId
    GROUP BY du.UnderlyingId, DATE(doc.DatePublished)
) d ON d.UnderlyingId = p.UnderlyingId AND d.PubDate = p.PriceDate;

SELECT * FROM STOCK_DAILY_SUMMARY ORDER BY UnderlyingId, SummaryDate;

-- Test 4: all documents about Apple in 2016, with their S3 location
SELECT u.Ticker, doc.Title, doc.DatePublished, a.DataType, a.S3URI
FROM UNDERLYING u
JOIN DOCUMENT_UNDERLYING du ON du.UnderlyingId = u.UnderlyingId
JOIN DOCUMENT doc           ON doc.DocumentId  = du.DocumentId
JOIN DATA_ASSET a           ON a.AssetId       = doc.AssetId
WHERE u.Ticker = 'AAPL'
  AND doc.DatePublished BETWEEN '2016-01-01' AND '2016-12-31 23:59:59';

-- Test 5: EXPLAIN shows the indexes being used (look at the "key" column)
EXPLAIN
SELECT doc.Title, doc.DatePublished
FROM DOCUMENT_UNDERLYING du
JOIN DOCUMENT doc ON doc.DocumentId = du.DocumentId
WHERE du.UnderlyingId = 1;

-- Test 6: EXPLAIN shows partition pruning (look at the "partitions" column: only p2016)
EXPLAIN
SELECT * FROM STOCK_DAILY_SUMMARY
WHERE SummaryDate BETWEEN '2016-01-01' AND '2016-12-31';
