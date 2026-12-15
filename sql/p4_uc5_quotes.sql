-- =====================================================================
-- p4_uc5_quotes.sql  (Project Part 4, use case 5)
-- Test data for the end-of-day process: closing option quotes and two
-- more limits that are checked at the end of the day.
-- Run ONCE, after p4_schema_update.sql. (setup_database.py runs it for you.)
-- Values are made up, like the rest of the test data.
-- =====================================================================

USE options_trading;

-- Closing quote of each test contract on 27 Apr 2016
INSERT INTO OPTION_QUOTE (ContractId, QuoteTime, Bid, Ask, ImpliedVol) VALUES
    (1, '2016-04-27 16:00:00',  2.400000,  2.600000, 0.280000),   -- AAPL CALL 100
    (2, '2016-04-27 16:00:00',  1.700000,  1.900000, 0.240000),   -- MSFT PUT 50
    (3, '2016-04-27 16:00:00', 21.500000, 22.500000, 0.350000),   -- AMZN CALL 650
    (4, '2016-04-27 16:00:00',  1.150000,  1.250000, 0.400000);   -- NVDA CALL 40

-- Limits checked by the end-of-day process (DELTA is also checked before each trade)
INSERT INTO RISK_LIMIT (PortfolioId, Metric, `MaxValue`, EffectiveDate) VALUES
    (1, 'VEGA',         500.000000,   '2016-01-04 09:00:00'),
    (1, 'MARKET_VALUE', 50000.000000, '2016-01-04 09:00:00');

SELECT * FROM OPTION_QUOTE;
