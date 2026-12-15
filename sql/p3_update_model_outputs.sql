USE options_trading;

-- 1. File stage: every existing row becomes RAW automatically (DEFAULT 'RAW')
ALTER TABLE DATA_ASSET
    ADD COLUMN AssetStage VARCHAR(10) NOT NULL DEFAULT 'RAW' AFTER FileFormat,
    ADD CONSTRAINT chk_asset_stage CHECK (AssetStage IN ('RAW', 'DERIVED')),
    ADD INDEX idx_asset_stage (AssetStage);

-- 2. Allow model outputs as a data type and the new file formats
ALTER TABLE DATA_ASSET DROP CHECK chk_asset_type;
ALTER TABLE DATA_ASSET DROP CHECK chk_asset_format;
ALTER TABLE DATA_ASSET
    ADD CONSTRAINT chk_asset_type
        CHECK (DataType IN ('STOCK_PRICES', 'TRANSCRIPT', 'NEWS', 'SOCIAL', 'MODEL_OUTPUT')),
    ADD CONSTRAINT chk_asset_format
        CHECK (FileFormat IN ('CSV', 'TXT', 'JOBLIB', 'PNG'));

-- 3. Linking table: one derived file can hold results for many calls,
--    and one call can appear in many derived files (e.g. a later model run)
CREATE TABLE DOCUMENT_OUTPUT (
    DocumentId     INT NOT NULL,          -- the original earnings call that was analyzed
    OutputAssetId  INT NOT NULL,          -- the DERIVED file that contains its results
    PRIMARY KEY (DocumentId, OutputAssetId),
    INDEX idx_docout_asset (OutputAssetId, DocumentId),               -- "all calls in this result file"
    CONSTRAINT fk_docout_document FOREIGN KEY (DocumentId)
        REFERENCES DOCUMENT (DocumentId) ON DELETE CASCADE,
    CONSTRAINT fk_docout_asset    FOREIGN KEY (OutputAssetId)
        REFERENCES DATA_ASSET (AssetId) ON DELETE RESTRICT
);
-- Note: "OutputAssetId must be a DERIVED asset" spans two tables, so a CHECK
-- constraint cannot enforce it; the loading script only links DERIVED assets.

-- ---------------------------------------------------------------------
-- Test data: register the 12-topic call-weights file and link it to the Apple call
-- ---------------------------------------------------------------------
INSERT INTO DATA_ASSET (S3URI, FileName, DataType, FileFormat, AssetStage, Source, DateCollected) VALUES
    ('s3://nyu-options-risk-datalake-2026-157824576898-us-east-2-an/processed/transcript_topics/nmf12_v1/call_weights/call_topic_weights.csv',
     'call_topic_weights.csv', 'MODEL_OUTPUT', 'CSV', 'DERIVED', 'TF-IDF + NMF topic model (12 topics)', NOW());

INSERT INTO DOCUMENT_OUTPUT (DocumentId, OutputAssetId)
SELECT d.DocumentId, a.AssetId
FROM DOCUMENT d
JOIN DATA_ASSET src ON src.AssetId = d.AssetId AND src.DataType = 'TRANSCRIPT'
JOIN DATA_ASSET a   ON a.FileName = 'call_topic_weights.csv';

-- ---------------------------------------------------------------------
-- TESTS (screenshot the results for the report)
-- ---------------------------------------------------------------------

-- Test A: the catalog now separates original and derived files
SELECT AssetId, FileName, DataType, FileFormat, AssetStage FROM DATA_ASSET ORDER BY AssetId;

-- Test B: for an Apple earnings call, find the original transcript AND the file with its model results
SELECT d.Title,
       src.S3URI AS transcript_file,
       outp.S3URI AS model_result_file
FROM UNDERLYING u
JOIN DOCUMENT_UNDERLYING du ON du.UnderlyingId = u.UnderlyingId
JOIN DOCUMENT d             ON d.DocumentId = du.DocumentId
JOIN DATA_ASSET src         ON src.AssetId = d.AssetId
JOIN DOCUMENT_OUTPUT o      ON o.DocumentId = d.DocumentId
JOIN DATA_ASSET outp        ON outp.AssetId = o.OutputAssetId
WHERE u.Ticker = 'AAPL';

-- Test C (optional): this should FAIL with a CHECK error, because 'CLEANED' is not a valid stage
-- INSERT INTO DATA_ASSET (S3URI, FileName, DataType, FileFormat, AssetStage, DateCollected)
--     VALUES ('s3://test/x.csv', 'x.csv', 'MODEL_OUTPUT', 'CSV', 'CLEANED', NOW());