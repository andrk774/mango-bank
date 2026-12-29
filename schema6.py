"""Transfer controls. Amounts are in kopecks. Legacy helpers must opt in."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_options(
 owner TEXT PRIMARY KEY REFERENCES profiles, daily INTEGER NOT NULL, minute INTEGER NOT NULL,
 helper_limit INTEGER NOT NULL, list_only INTEGER NOT NULL, cooldown INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transfer_contacts(
 owner TEXT REFERENCES profiles, peer TEXT REFERENCES profiles, kind TEXT NOT NULL,
 PRIMARY KEY(owner,kind,peer));
CREATE TABLE IF NOT EXISTS transfer_clock(
 tx TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES profiles,
 peer TEXT NOT NULL REFERENCES profiles, at INTEGER NOT NULL, amount INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS clock_by_time ON transfer_clock(owner,at DESC);
CREATE INDEX IF NOT EXISTS clock_by_peer ON transfer_clock(owner,peer,at DESC);
CREATE INDEX IF NOT EXISTS transfer_parties ON ledger(name,counterparty,amount);
CREATE TABLE IF NOT EXISTS guard_consent(
 owner TEXT PRIMARY KEY REFERENCES guardians(owner) ON DELETE CASCADE,
 status TEXT NOT NULL CHECK(status IN ('invited','accepted','left')), updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS guard_delay(
 owner TEXT PRIMARY KEY REFERENCES profiles, until_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS guard_history(
 id TEXT PRIMARY KEY REFERENCES permissions(id) ON DELETE CASCADE,
 decided INTEGER NOT NULL, reason TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS helper_actions ON permissions(helper,state,expires);
INSERT OR IGNORE INTO guard_consent SELECT owner,'invited',0 FROM guardians;
"""
SCHEMA += """
CREATE TABLE IF NOT EXISTS family_scopes (
 invitation TEXT PRIMARY KEY REFERENCES family_access(id) ON DELETE CASCADE ON UPDATE CASCADE,
 since TEXT NOT NULL,until_day TEXT NOT NULL,read_only INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS family_blocks (
 member TEXT REFERENCES profiles, owner TEXT REFERENCES profiles, PRIMARY KEY(member,owner));
CREATE TABLE IF NOT EXISTS family_aliases (
 family TEXT REFERENCES families(id) ON DELETE CASCADE, member TEXT REFERENCES profiles,
 alias TEXT NOT NULL, PRIMARY KEY(family,member), UNIQUE(family,alias));
CREATE TABLE IF NOT EXISTS family_archive (
 family TEXT PRIMARY KEY REFERENCES families(id), archived INTEGER NOT NULL);
"""
SCHEMA += """
CREATE TABLE IF NOT EXISTS transfer_returns(
 owner TEXT REFERENCES profiles, k TEXT NOT NULL, original TEXT NOT NULL,
 PRIMARY KEY(owner,k), FOREIGN KEY(original,owner) REFERENCES ledger(tx,name));
CREATE INDEX IF NOT EXISTS by_original ON transfer_returns(owner, original);
"""
SCHEMA += """
CREATE TABLE IF NOT EXISTS guard_visibility(
 id TEXT PRIMARY KEY REFERENCES guard_history(id) ON DELETE CASCADE,
 owner TEXT NOT NULL REFERENCES guard_consent(owner) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS visibility_owner ON guard_visibility(owner);
CREATE TABLE IF NOT EXISTS family_handover(
 family TEXT PRIMARY KEY REFERENCES families(id),
 invitation TEXT UNIQUE REFERENCES family_access(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL);
"""
