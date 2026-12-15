-- =====================================================================
-- Refresh the materialized table STOCK_DAILY_SUMMARY.
-- Run after new prices or documents are loaded (e.g. nightly).
-- =====================================================================

USE options_trading;

TRUNCATE TABLE STOCK_DAILY_SUMMARY;

INSERT INTO STOCK_DAILY_SUMMARY
    (UnderlyingId, SummaryDate, ClosePrice, DailyReturn,
     NewsCount, SocialCount, TranscriptCount, RefreshedAt)
SELECT p.UnderlyingId,
       p.PriceDate,
       p.ClosePrice,
       p.ClosePrice / LAG(p.ClosePrice) OVER (PARTITION BY p.UnderlyingId ORDER BY p.PriceDate) - 1,
       COALESCE(d.NewsCount, 0),
       COALESCE(d.SocialCount, 0),
       COALESCE(d.TranscriptCount, 0),
       NOW()
FROM STOCK_PRICE p
LEFT JOIN (
    SELECT du.UnderlyingId,
           DATE(doc.DatePublished)        AS PubDate,
           SUM(a.DataType = 'NEWS')       AS NewsCount,
           SUM(a.DataType = 'SOCIAL')     AS SocialCount,
           SUM(a.DataType = 'TRANSCRIPT') AS TranscriptCount
    FROM DOCUMENT_UNDERLYING du
    JOIN DOCUMENT   doc ON doc.DocumentId = du.DocumentId
    JOIN DATA_ASSET a   ON a.AssetId      = doc.AssetId
    GROUP BY du.UnderlyingId, DATE(doc.DatePublished)
) d ON d.UnderlyingId = p.UnderlyingId
   AND d.PubDate      = p.PriceDate;
