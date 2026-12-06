DROP TABLE IF EXISTS executions;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS uat_validation_runs;
DROP TABLE IF EXISTS clients;

CREATE TABLE clients (
    client_id      SERIAL PRIMARY KEY,
    sender_comp_id VARCHAR(40) UNIQUE NOT NULL,
    client_name    VARCHAR(100) NOT NULL,
    client_type    VARCHAR(20) NOT NULL CHECK (client_type IN ('BUY_SIDE', 'SELL_SIDE')),
    region         VARCHAR(20) NOT NULL CHECK (region IN ('US', 'EU', 'CA', 'APAC'))
);

CREATE TABLE orders (
    order_id       VARCHAR(40) PRIMARY KEY,
    client_id      INT NOT NULL REFERENCES clients(client_id),
    cl_ord_id      VARCHAR(40) NOT NULL,
    symbol         VARCHAR(20) NOT NULL,
    asset_class    VARCHAR(20) NOT NULL CHECK (asset_class IN ('EQUITY', 'FUTURES', 'FX')),
    side           CHAR(1) NOT NULL CHECK (side IN ('B', 'S')),
    algo_name      VARCHAR(30) NOT NULL,
    order_qty      NUMERIC(18, 4) NOT NULL CHECK (order_qty > 0),
    limit_px       NUMERIC(18, 6),
    arrival_mid_px NUMERIC(18, 6) NOT NULL,
    status         VARCHAR(20) NOT NULL,
    reject_reason  TEXT,
    created_at     TIMESTAMPTZ NOT NULL,
    ack_at         TIMESTAMPTZ
);

CREATE TABLE executions (
    exec_id     VARCHAR(50) PRIMARY KEY,
    order_id    VARCHAR(40) NOT NULL REFERENCES orders(order_id),
    exec_type   VARCHAR(20) NOT NULL,
    last_qty    NUMERIC(18, 4) NOT NULL CHECK (last_qty >= 0),
    last_px     NUMERIC(18, 6) NOT NULL CHECK (last_px >= 0),
    venue       VARCHAR(30),
    exec_time   TIMESTAMPTZ NOT NULL
);

CREATE TABLE uat_validation_runs (
    run_id               SERIAL PRIMARY KEY,
    sender_comp_id       VARCHAR(40) NOT NULL,
    run_timestamp        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    total_messages       INT NOT NULL,
    checksum_errors      INT NOT NULL,
    sequence_gaps        INT NOT NULL,
    invariant_errors     INT NOT NULL,
    slow_acks            INT NOT NULL,
    recon_breaks         INT NOT NULL,
    certification_status VARCHAR(20) NOT NULL CHECK (certification_status IN ('PASS', 'FAIL'))
);

CREATE INDEX idx_orders_client_created ON orders (client_id, created_at);
CREATE INDEX idx_executions_order_id ON executions (order_id);