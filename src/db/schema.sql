
CREATE TABLE IF NOT EXISTS items (
    item_id   INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE,
    unit      TEXT NOT NULL,
    aliases   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS locations (
    location_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    priority    INTEGER NOT NULL CHECK (priority BETWEEN 1 AND 5),
    aliases     TEXT NOT NULL DEFAULT ''
);


CREATE TABLE IF NOT EXISTS inventory (
    item_id   INTEGER PRIMARY KEY REFERENCES items(item_id),
    on_hand   INTEGER NOT NULL DEFAULT 0,
    reserved  INTEGER NOT NULL DEFAULT 0,
    CHECK (on_hand >= 0),
    CHECK (reserved >= 0),
    CHECK (reserved <= on_hand)
);

CREATE TABLE IF NOT EXISTS requests (
    request_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    location_id INTEGER NOT NULL REFERENCES locations(location_id),
    item_id     INTEGER NOT NULL REFERENCES items(item_id),
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    status      TEXT NOT NULL DEFAULT 'OPEN'
                CHECK (status IN ('OPEN', 'PARTIAL', 'WAITLISTED', 'ALLOCATED', 'CANCELLED')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- rule: one live request per location and item (no duplicate requests)
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_active_request
    ON requests (location_id, item_id)
    WHERE status IN ('OPEN', 'PARTIAL', 'WAITLISTED', 'ALLOCATED');

CREATE INDEX IF NOT EXISTS ix_requests_status ON requests (status);

CREATE TABLE IF NOT EXISTS allocations (
    allocation_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id       INTEGER NOT NULL REFERENCES requests(request_id),
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    execution_status TEXT NOT NULL DEFAULT 'SIMULATED'
                     CHECK (execution_status IN ('SIMULATED', 'REVERSED')),
    created_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_allocations_request ON allocations (request_id);

-- rule: allocations for a request can never add up to more than it asked for
-- (no duplicate allocation), whatever the calling code does.
CREATE TRIGGER IF NOT EXISTS trg_allocation_within_request
BEFORE INSERT ON allocations
FOR EACH ROW
WHEN NEW.execution_status = 'SIMULATED'
BEGIN
    SELECT RAISE(ABORT, 'allocation exceeds the requested quantity')
    WHERE (
        SELECT COALESCE(SUM(quantity), 0)
        FROM allocations
        WHERE request_id = NEW.request_id AND execution_status = 'SIMULATED'
    ) + NEW.quantity > (
        SELECT quantity FROM requests WHERE request_id = NEW.request_id
    );
END;

CREATE TABLE IF NOT EXISTS audit_log (
    log_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actor     TEXT NOT NULL,
    action    TEXT NOT NULL,
    status    TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT '{}'
);
