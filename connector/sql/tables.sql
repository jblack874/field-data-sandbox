-- connector/sql/tables.sql
-- Oracle DDL for SCADA tables and idempotent staging load.

CREATE TABLE SCADA_DEVICE (
    device_id       NUMBER(10)      NOT NULL,
    device_type     VARCHAR2(32)    NOT NULL,
    well_id         NUMBER(10),
    compressor_id   NUMBER(10),
    created_at      TIMESTAMP       DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT PK_SCADA_DEVICE PRIMARY KEY (device_id)
);

CREATE TABLE SCADA_TAG (
    device_id       NUMBER(10)      NOT NULL,
    channel         VARCHAR2(32)    NOT NULL,
    field_id        VARCHAR2(32)    NOT NULL,
    data_type       VARCHAR2(16)    NOT NULL,
    unit            VARCHAR2(32),
    CONSTRAINT PK_SCADA_TAG PRIMARY KEY (device_id, channel, field_id),
    CONSTRAINT FK_SCADA_TAG_DEVICE FOREIGN KEY (device_id)
        REFERENCES SCADA_DEVICE (device_id)
);

CREATE TABLE SCADA_READING (
    device_id       NUMBER(10)      NOT NULL,
    channel         VARCHAR2(32)    NOT NULL,
    field_id        VARCHAR2(32)    NOT NULL,
    reading_time    TIMESTAMP       NOT NULL,
    num_value       BINARY_DOUBLE,
    text_value      VARCHAR2(256),
    loaded_at       TIMESTAMP       DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT PK_SCADA_READING PRIMARY KEY (device_id, channel, field_id, reading_time)
);

CREATE INDEX IX_SCADA_READING_TIME ON SCADA_READING (reading_time);

-- Staging table for batched bind-variable loads prior to MERGE.
CREATE GLOBAL TEMPORARY TABLE STG_SCADA_READING (
    batch_id        VARCHAR2(64)    NOT NULL,
    device_id       NUMBER(10)      NOT NULL,
    channel         VARCHAR2(32)    NOT NULL,
    field_id        VARCHAR2(32)    NOT NULL,
    reading_time    TIMESTAMP       NOT NULL,
    num_value       BINARY_DOUBLE,
    text_value      VARCHAR2(256)
) ON COMMIT DELETE ROWS;
