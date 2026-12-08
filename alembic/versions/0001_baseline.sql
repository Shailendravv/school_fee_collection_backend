-- Baseline schema. Copied from docs/PRD.md §6 and docs/DATABASE.md §3 and §5.
-- Applied migrations are never edited: change the schema with a new revision.

CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- docs/PRD.md §6
CREATE TYPE user_role AS ENUM ('cashier','accountant','admin','parent');
CREATE TYPE payment_mode AS ENUM ('cash','upi','cheque','dd','card','online');
CREATE TYPE cheque_status AS ENUM ('pending','cleared','bounced');
CREATE TYPE invoice_status AS ENUM ('open','partial','paid','cancelled');
CREATE TYPE fee_frequency AS ENUM ('monthly','quarterly','term','annual','one_time');
CREATE TYPE expense_status AS ENUM ('draft','submitted','verified','approved','rejected','disbursed');
CREATE TYPE txn_kind AS ENUM ('payment','reversal','adjustment','refund');

CREATE TABLE users (
  id            BIGSERIAL PRIMARY KEY,
  email         CITEXT UNIQUE,
  phone         VARCHAR(15) UNIQUE,
  full_name     TEXT NOT NULL,
  password_hash TEXT,
  role          user_role NOT NULL,
  is_active     BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (email IS NOT NULL OR phone IS NOT NULL)
);

CREATE TABLE academic_years (
  id         SERIAL PRIMARY KEY,
  label      VARCHAR(9) NOT NULL UNIQUE,          -- '2026-27'
  starts_on  DATE NOT NULL,
  ends_on    DATE NOT NULL,
  is_current BOOLEAN NOT NULL DEFAULT FALSE,
  CHECK (ends_on > starts_on)
);
CREATE UNIQUE INDEX one_current_year ON academic_years (is_current) WHERE is_current;

CREATE TABLE classes (
  id    SERIAL PRIMARY KEY,
  name  VARCHAR(20) NOT NULL UNIQUE,              -- 'Class 5'
  sort  SMALLINT NOT NULL
);

CREATE TABLE students (
  id            BIGSERIAL PRIMARY KEY,
  admission_no  VARCHAR(30) NOT NULL UNIQUE,
  name          TEXT NOT NULL,
  class_id      INT NOT NULL REFERENCES classes(id),
  section       VARCHAR(5),
  parent_name   TEXT,
  parent_phone  VARCHAR(15),
  parent_user_id BIGINT REFERENCES users(id),
  category      VARCHAR(30) NOT NULL DEFAULT 'general',
  status        VARCHAR(20) NOT NULL DEFAULT 'active',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX students_name_trgm ON students USING gin (name gin_trgm_ops);
CREATE INDEX students_parent_phone ON students (parent_phone);
CREATE INDEX students_class ON students (class_id, section);

CREATE TABLE fee_heads (
  id        SERIAL PRIMARY KEY,
  name      VARCHAR(50) NOT NULL UNIQUE,          -- 'Tuition'
  frequency fee_frequency NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE fee_structures (
  id               SERIAL PRIMARY KEY,
  academic_year_id INT NOT NULL REFERENCES academic_years(id),
  class_id         INT NOT NULL REFERENCES classes(id),
  category         VARCHAR(30) NOT NULL DEFAULT 'general',
  fee_head_id      INT NOT NULL REFERENCES fee_heads(id),
  amount           NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
  due_day          SMALLINT NOT NULL CHECK (due_day BETWEEN 1 AND 28),
  version          SMALLINT NOT NULL DEFAULT 1,
  UNIQUE (academic_year_id, class_id, category, fee_head_id, version)
);

CREATE TABLE student_invoices (
  id               BIGSERIAL PRIMARY KEY,
  student_id       BIGINT NOT NULL REFERENCES students(id),
  academic_year_id INT NOT NULL REFERENCES academic_years(id),
  period_key       VARCHAR(20) NOT NULL,          -- '2026-04', '2026-Q1', 'T1'
  due_date         DATE NOT NULL,
  subtotal         NUMERIC(12,2) NOT NULL CHECK (subtotal >= 0),
  discount_amount  NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (discount_amount >= 0),
  late_fee         NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (late_fee >= 0),
  total_amount     NUMERIC(12,2) NOT NULL CHECK (total_amount >= 0),
  status           invoice_status NOT NULL DEFAULT 'open',
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (student_id, academic_year_id, period_key),   -- makes generation idempotent
  CHECK (total_amount = subtotal - discount_amount + late_fee)
);
CREATE INDEX invoices_due ON student_invoices (status, due_date);

CREATE TABLE student_invoice_lines (
  id          BIGSERIAL PRIMARY KEY,
  invoice_id  BIGINT NOT NULL REFERENCES student_invoices(id),
  fee_head_id INT REFERENCES fee_heads(id),
  description TEXT NOT NULL,
  amount      NUMERIC(12,2) NOT NULL,
  line_type   VARCHAR(20) NOT NULL DEFAULT 'fee'  -- fee | concession | late_fee
);

-- One counter row per academic year, locked FOR UPDATE inside the payment transaction.
-- A bare SEQUENCE is not used because sequences skip numbers on rollback.
CREATE TABLE receipt_sequences (
  year      SMALLINT PRIMARY KEY,
  last_no   INT NOT NULL DEFAULT 0
);

CREATE TABLE fee_transactions (
  id              BIGSERIAL PRIMARY KEY,
  invoice_id      BIGINT NOT NULL REFERENCES student_invoices(id),
  receipt_no      VARCHAR(20) NOT NULL,           -- 'REC-2026-0042'; several rows can share one receipt
  kind            txn_kind NOT NULL DEFAULT 'payment',
  amount_paid     NUMERIC(12,2) NOT NULL CHECK (amount_paid <> 0),
  payment_mode    payment_mode NOT NULL,
  gateway_ref     VARCHAR(100),
  cheque_no       VARCHAR(20),
  cheque_status   cheque_status,
  reverses_id     BIGINT REFERENCES fee_transactions(id),
  idempotency_key UUID,
  collected_by    BIGINT NOT NULL REFERENCES users(id),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((kind = 'payment' AND amount_paid > 0) OR kind <> 'payment'),
  CHECK ((kind = 'reversal') = (reverses_id IS NOT NULL))
);
CREATE UNIQUE INDEX fee_txn_gateway_ref ON fee_transactions (gateway_ref) WHERE gateway_ref IS NOT NULL AND kind = 'payment';
CREATE INDEX fee_txn_receipt ON fee_transactions (receipt_no);
CREATE INDEX fee_txn_dcr ON fee_transactions (collected_by, created_at);

-- Cheque status changes are recorded as events, so fee_transactions rows stay untouched.
CREATE TABLE cheque_events (
  id             BIGSERIAL PRIMARY KEY,
  transaction_id BIGINT NOT NULL REFERENCES fee_transactions(id),
  status         cheque_status NOT NULL,
  noted_by       BIGINT NOT NULL REFERENCES users(id),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE idempotency_keys (
  key           UUID PRIMARY KEY,
  user_id       BIGINT REFERENCES users(id),
  request_hash  TEXT NOT NULL,
  response_body JSONB,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE approvals (
  id           BIGSERIAL PRIMARY KEY,
  kind         VARCHAR(30) NOT NULL,              -- concession | waiver | refund | reversal | expense
  entity_type  VARCHAR(30) NOT NULL,
  entity_id    BIGINT NOT NULL,
  requested_by BIGINT NOT NULL REFERENCES users(id),
  decided_by   BIGINT REFERENCES users(id),
  decision     VARCHAR(10),                       -- approved | rejected
  note         TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  decided_at   TIMESTAMPTZ,
  CHECK (decided_by IS NULL OR decided_by <> requested_by)   -- maker-checker
);

CREATE TABLE expense_categories (
  id           SERIAL PRIMARY KEY,
  name         VARCHAR(60) NOT NULL UNIQUE,
  cost_center  VARCHAR(60),
  budget_limit NUMERIC(12,2) CHECK (budget_limit >= 0)
);

CREATE TABLE expenses (
  id            BIGSERIAL PRIMARY KEY,
  voucher_no    VARCHAR(20) NOT NULL UNIQUE,
  category_id   INT NOT NULL REFERENCES expense_categories(id),
  vendor_name   TEXT NOT NULL,
  amount        NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  bill_file_url TEXT,
  status        expense_status NOT NULL DEFAULT 'draft',
  submitted_by  BIGINT NOT NULL REFERENCES users(id),
  approved_by   BIGINT REFERENCES users(id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (approved_by IS NULL OR approved_by <> submitted_by)
);
CREATE INDEX expenses_category_status ON expenses (category_id, status, created_at);

CREATE TABLE expense_approvals (
  id          BIGSERIAL PRIMARY KEY,
  expense_id  BIGINT NOT NULL REFERENCES expenses(id),
  from_status expense_status,
  to_status   expense_status NOT NULL,
  actor_id    BIGINT NOT NULL REFERENCES users(id),
  note        TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
  id          BIGSERIAL PRIMARY KEY,
  user_id     BIGINT REFERENCES users(id),
  action      VARCHAR(50) NOT NULL,
  entity_type VARCHAR(30) NOT NULL,
  entity_id   BIGINT,
  old_value   JSONB,
  new_value   JSONB,
  ip_address  INET,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_entity ON audit_logs (entity_type, entity_id);
CREATE INDEX audit_user_time ON audit_logs (user_id, created_at);

-- Append-only enforcement
CREATE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% on % is not allowed: table is append-only', TG_OP, TG_TABLE_NAME;
END $$;
CREATE TRIGGER fee_transactions_append_only BEFORE UPDATE OR DELETE ON fee_transactions
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER cheque_events_append_only BEFORE UPDATE OR DELETE ON cheque_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
-- Also: the application DB role gets INSERT/SELECT only on these tables (REVOKE UPDATE, DELETE, TRUNCATE).

-- docs/DATABASE.md §3
-- Auth
CREATE TABLE refresh_tokens (
  id           BIGSERIAL PRIMARY KEY,
  user_id      BIGINT NOT NULL REFERENCES users(id),
  family_id    UUID NOT NULL,                     -- all rotations of one login share a family
  token_hash   TEXT NOT NULL UNIQUE,              -- SHA-256 of the opaque token
  expires_at   TIMESTAMPTZ NOT NULL,
  revoked_at   TIMESTAMPTZ,
  replaced_by  BIGINT REFERENCES refresh_tokens(id),
  user_agent   TEXT,
  ip_address   INET,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX refresh_tokens_user ON refresh_tokens (user_id) WHERE revoked_at IS NULL;

CREATE TABLE otp_challenges (
  id           BIGSERIAL PRIMARY KEY,
  phone        VARCHAR(15) NOT NULL,
  code_hash    TEXT NOT NULL,
  attempts     SMALLINT NOT NULL DEFAULT 0 CHECK (attempts <= 5),
  expires_at   TIMESTAMPTZ NOT NULL,
  consumed_at  TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX otp_phone_time ON otp_challenges (phone, created_at);

-- Single-row settings (values come from the school, never invented)
CREATE TABLE school_settings (
  id                          SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  school_name                 TEXT,
  address                     TEXT,
  letterhead_object_key       TEXT,              -- R2 key of the logo/letterhead image
  expense_approval_threshold  NUMERIC(12,2) CHECK (expense_approval_threshold >= 0),
  receipt_prefix              VARCHAR(10) NOT NULL DEFAULT 'REC',
  updated_by                  BIGINT REFERENCES users(id),
  updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Fee rules
CREATE TABLE concessions (
  id               BIGSERIAL PRIMARY KEY,
  student_id       BIGINT NOT NULL REFERENCES students(id),
  academic_year_id INT NOT NULL REFERENCES academic_years(id),
  fee_head_id      INT NOT NULL REFERENCES fee_heads(id),
  kind             VARCHAR(10) NOT NULL CHECK (kind IN ('percent','fixed')),
  value            NUMERIC(12,2) NOT NULL CHECK (value > 0),
  reason           TEXT NOT NULL,
  status           VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
  approval_id      BIGINT REFERENCES approvals(id),
  created_by       BIGINT NOT NULL REFERENCES users(id),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (kind <> 'percent' OR value <= 100)
);
CREATE INDEX concessions_student ON concessions (student_id, academic_year_id) WHERE status = 'approved';

CREATE TABLE late_fee_rules (
  id               SERIAL PRIMARY KEY,
  academic_year_id INT NOT NULL REFERENCES academic_years(id),
  fee_head_id      INT REFERENCES fee_heads(id),   -- NULL = applies to the whole invoice
  mode             VARCHAR(10) NOT NULL CHECK (mode IN ('flat','per_day')),
  amount           NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  grace_days       SMALLINT NOT NULL DEFAULT 0 CHECK (grace_days >= 0),
  cap              NUMERIC(12,2) CHECK (cap IS NULL OR cap > 0),
  is_active        BOOLEAN NOT NULL DEFAULT TRUE
);

-- Line-level allocation of each ledger row (append-only, like fee_transactions)
CREATE TABLE fee_transaction_allocations (
  id              BIGSERIAL PRIMARY KEY,
  transaction_id  BIGINT NOT NULL REFERENCES fee_transactions(id),
  invoice_line_id BIGINT NOT NULL REFERENCES student_invoice_lines(id),
  amount          NUMERIC(12,2) NOT NULL CHECK (amount <> 0)
);
CREATE INDEX fta_line ON fee_transaction_allocations (invoice_line_id);
CREATE INDEX fta_txn  ON fee_transaction_allocations (transaction_id);

-- Online payments
CREATE TABLE payment_orders (
  id               BIGSERIAL PRIMARY KEY,
  gateway          VARCHAR(20) NOT NULL,
  gateway_order_id VARCHAR(100) UNIQUE,
  student_id       BIGINT NOT NULL REFERENCES students(id),
  amount           NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  lines            JSONB NOT NULL,                 -- [{invoice_line_id, amount}], fixed at order time
  status           VARCHAR(10) NOT NULL DEFAULT 'created' CHECK (status IN ('created','paid','failed','expired')),
  idempotency_key  UUID NOT NULL UNIQUE,
  created_by       BIGINT NOT NULL REFERENCES users(id),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  paid_at          TIMESTAMPTZ
);
CREATE INDEX payment_orders_pending ON payment_orders (status, created_at) WHERE status = 'created';

-- Budgets (replaces the single expense_categories.budget_limit for term/annual periods)
CREATE TABLE budgets (
  id               SERIAL PRIMARY KEY,
  category_id      INT NOT NULL REFERENCES expense_categories(id),
  academic_year_id INT NOT NULL REFERENCES academic_years(id),
  period_key       VARCHAR(10) NOT NULL,           -- 'ANNUAL', 'T1', 'T2', 'T3'
  amount           NUMERIC(12,2) NOT NULL CHECK (amount >= 0),
  UNIQUE (category_id, academic_year_id, period_key)
);

-- Reconciliation (A7)
CREATE TABLE reconciliation_imports (
  id           BIGSERIAL PRIMARY KEY,
  source       VARCHAR(20) NOT NULL CHECK (source IN ('bank','gateway')),
  file_key     TEXT NOT NULL,                       -- R2 object key of the uploaded CSV
  period_from  DATE NOT NULL,
  period_to    DATE NOT NULL,
  uploaded_by  BIGINT NOT NULL REFERENCES users(id),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE reconciliation_lines (
  id                BIGSERIAL PRIMARY KEY,
  import_id         BIGINT NOT NULL REFERENCES reconciliation_imports(id),
  txn_date          DATE NOT NULL,
  reference         VARCHAR(100),
  amount            NUMERIC(12,2) NOT NULL,
  matched_txn_id    BIGINT REFERENCES fee_transactions(id),
  match_status      VARCHAR(10) NOT NULL DEFAULT 'unmatched' CHECK (match_status IN ('matched','unmatched','ignored'))
);
CREATE INDEX recon_lines_import ON reconciliation_lines (import_id, match_status);

-- Reminders and OTP delivery log (phone stored masked)
CREATE TABLE notification_log (
  id            BIGSERIAL PRIMARY KEY,
  student_id    BIGINT REFERENCES students(id),
  channel       VARCHAR(10) NOT NULL CHECK (channel IN ('sms','whatsapp','email')),
  template      VARCHAR(40) NOT NULL,
  recipient     VARCHAR(20) NOT NULL,              -- masked, e.g. '98xxxxxx21'
  status        VARCHAR(10) NOT NULL CHECK (status IN ('queued','sent','failed')),
  provider_ref  VARCHAR(100),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Scheduled job runs (idempotent per job + period)
CREATE TABLE job_runs (
  id           BIGSERIAL PRIMARY KEY,
  job          VARCHAR(40) NOT NULL,
  run_key      VARCHAR(40) NOT NULL,               -- e.g. '2026-12-08' or '2026-12'
  status       VARCHAR(10) NOT NULL CHECK (status IN ('running','succeeded','failed')),
  detail       JSONB,
  started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at  TIMESTAMPTZ,
  UNIQUE (job, run_key)
);

CREATE TRIGGER fta_append_only BEFORE UPDATE OR DELETE ON fee_transaction_allocations
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- docs/AUTHENTICATION.md §3
ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT FALSE;

-- docs/DATABASE.md §5
CREATE INDEX invoices_student ON student_invoices (student_id);
CREATE INDEX invoice_lines_invoice ON student_invoice_lines (invoice_id);
CREATE INDEX cheque_events_txn ON cheque_events (transaction_id, created_at);
CREATE INDEX expense_approvals_expense ON expense_approvals (expense_id);
CREATE INDEX approvals_pending ON approvals (kind, created_at) WHERE decision IS NULL;

-- Application role. NOLOGIN here; login and password are set outside migrations.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'eduledger_app') THEN
    CREATE ROLE eduledger_app NOLOGIN;
  END IF;
END $$;
GRANT USAGE ON SCHEMA public TO eduledger_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO eduledger_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO eduledger_app;
REVOKE UPDATE ON fee_transactions, fee_transaction_allocations, cheque_events, audit_logs
  FROM eduledger_app;
REVOKE INSERT, UPDATE ON alembic_version FROM eduledger_app;
-- DELETE and TRUNCATE are never granted: the application does not hard-delete.
