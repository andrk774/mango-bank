"""Additive merchant records. No tokens, checkout links or payment instructions."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_limits(
 name TEXT, role TEXT DEFAULT 'read' CHECK(role='read'), owner TEXT,
 expires INTEGER, ceiling INTEGER CHECK(ceiling>0), PRIMARY KEY(name,owner),
 FOREIGN KEY(name,role,owner) REFERENCES grants(name,role,scope) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS shop_usage(
 owner TEXT REFERENCES profiles, name TEXT REFERENCES profiles, role TEXT,
 at INTEGER NOT NULL, PRIMARY KEY(owner,name,role));
CREATE TABLE IF NOT EXISTS risk_votes(
 flag INTEGER PRIMARY KEY REFERENCES flags ON DELETE CASCADE,
 actor TEXT REFERENCES profiles, decision TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS risk_history(
 id INTEGER PRIMARY KEY, flag INTEGER REFERENCES flags, opened INTEGER, closed INTEGER,
 evidence TEXT, inputs TEXT, decision TEXT, reviewer TEXT, first_reviewer TEXT);
CREATE INDEX IF NOT EXISTS risk_by_case ON risk_history(flag,id);
CREATE TABLE IF NOT EXISTS refund_checks(
 bill TEXT, kind TEXT, ref TEXT, checked INTEGER NOT NULL, PRIMARY KEY(bill,kind,ref),
 FOREIGN KEY(bill,kind,ref) REFERENCES inbox ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS refund_changes(
 id INTEGER PRIMARY KEY, bill TEXT REFERENCES bills, at INTEGER NOT NULL,
 amount INTEGER CHECK(amount>0), cumulative INTEGER CHECK(cumulative>0));
CREATE INDEX IF NOT EXISTS refund_day ON refund_changes(at,bill);
CREATE INDEX IF NOT EXISTS refund_by_bill ON refund_changes(bill,id);
CREATE TABLE IF NOT EXISTS merchant_orders(
 owner TEXT REFERENCES profiles, external TEXT NOT NULL, bill TEXT UNIQUE REFERENCES bills,
 PRIMARY KEY(owner,external));
CREATE TABLE IF NOT EXISTS packing(
 bill TEXT PRIMARY KEY REFERENCES bills, actor TEXT REFERENCES profiles, ready INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS shop_registers(
 id INTEGER PRIMARY KEY, owner TEXT REFERENCES profiles, provider TEXT, mode TEXT,
 shop TEXT, day TEXT, offset_minutes INTEGER, fingerprints TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS shop_register_day ON shop_registers(owner,provider,mode,shop,day,offset_minutes,id);
CREATE TABLE IF NOT EXISTS payout_versions(
 id INTEGER PRIMARY KEY, bill TEXT REFERENCES bills, at INTEGER, actor TEXT REFERENCES profiles,
 amount INTEGER, fee INTEGER, held INTEGER, rate INTEGER, reason TEXT);
CREATE INDEX IF NOT EXISTS payout_by_version ON payout_versions(bill,id);
CREATE TABLE IF NOT EXISTS payout_batches(
 id INTEGER PRIMARY KEY, owner TEXT REFERENCES profiles, provider TEXT, mode TEXT, reference TEXT,
 digest TEXT, amount INTEGER, unallocated INTEGER, actor TEXT REFERENCES profiles, at INTEGER,
 UNIQUE(owner,provider,mode,reference));
CREATE TABLE IF NOT EXISTS payout_parts(
 batch INTEGER REFERENCES payout_batches, bill TEXT REFERENCES bills, amount INTEGER, fee INTEGER,
 PRIMARY KEY(batch,bill));
CREATE INDEX IF NOT EXISTS payout_by_bill ON payout_parts(bill,batch);
CREATE VIEW IF NOT EXISTS payout_state AS
 SELECT p.*,coalesce(v.held,0) held,v.rate FROM payouts p LEFT JOIN payout_versions v
 ON v.id=(SELECT max(id) FROM payout_versions WHERE bill=p.bill);
CREATE TABLE IF NOT EXISTS expense_tags(
 expense INTEGER PRIMARY KEY REFERENCES expenses, mode TEXT, bill TEXT REFERENCES bills, category TEXT);
CREATE INDEX IF NOT EXISTS cost_by_bill ON expense_tags(bill);
CREATE TABLE IF NOT EXISTS shop_budgets(
 owner TEXT REFERENCES profiles, month TEXT, category TEXT, mode TEXT, amount INTEGER,
 PRIMARY KEY(owner,month,category,mode));
CREATE TABLE IF NOT EXISTS review_terms(
 review INTEGER PRIMARY KEY REFERENCES opinions, days INTEGER);
CREATE TABLE IF NOT EXISTS shop_drafts(
 owner TEXT REFERENCES profiles, actor TEXT REFERENCES profiles, draft TEXT NOT NULL,
 PRIMARY KEY(owner,actor));
CREATE TABLE IF NOT EXISTS shop_products(
 owner TEXT REFERENCES profiles, sku TEXT, title TEXT NOT NULL, price INTEGER NOT NULL,
 PRIMARY KEY(owner,sku));
CREATE TABLE IF NOT EXISTS shop_disputes(
 bill TEXT PRIMARY KEY REFERENCES bills, amount INTEGER NOT NULL, actor TEXT REFERENCES profiles,
 created INTEGER NOT NULL, internal TEXT, partner TEXT, closed INTEGER);
"""
