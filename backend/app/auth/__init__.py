"""W1 simple login (ADR 0008): email + password or 4-digit PIN, a new email creates the account.

Modules: hashing (stdlib scrypt + policy), lockout (5 wrong tries / 15 min), clock (injectable time), limits (per-IP
rate limit), session (signed cookie), csrf (Origin / Fetch-Metadata check), roles (owner / approver / viewer, admin
flag), schema (adds the new user columns to an older local SQLite file).
"""
