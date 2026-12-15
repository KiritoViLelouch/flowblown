CREATE TABLE semantic_policy (
    id INTEGER PRIMARY KEY CHECK(id=1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    model_id TEXT,
    request_limit INTEGER NOT NULL DEFAULT 0 CHECK(request_limit BETWEEN 0 AND 100),
    token_limit INTEGER NOT NULL DEFAULT 0 CHECK(token_limit BETWEEN 0 AND 10000000),
    cost_limit INTEGER NOT NULL DEFAULT 0 CHECK(cost_limit BETWEEN 0 AND 100000000),
    input_price INTEGER NOT NULL DEFAULT 0 CHECK(input_price BETWEEN 0 AND 100000000),
    output_price INTEGER NOT NULL DEFAULT 0 CHECK(output_price BETWEEN 0 AND 100000000)
);
INSERT INTO semantic_policy(id) VALUES(1);
