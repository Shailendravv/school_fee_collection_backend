-- The API signs in as eduledger_api, which holds only what migration 0001 grants to
-- eduledger_app. Migrations and tests keep using postgres. Local-only password.
CREATE ROLE eduledger_app NOLOGIN;
CREATE ROLE eduledger_api LOGIN PASSWORD 'eduledger_api' IN ROLE eduledger_app;
