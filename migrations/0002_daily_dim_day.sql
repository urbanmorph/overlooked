-- Reads by dimension over recent days (24 Dec 2026): "top species in 30 days" went through idx_daily_dim (dim, key)
-- and read every species row since October (7.9 lakh rows, 2 seconds), and D1 refused reads as overloaded. With
-- (dim, day, key) a read of the last 30 days stops at 30 days. idx_daily_dim served no query that this one does not.
CREATE INDEX IF NOT EXISTS idx_daily_dim_day ON daily (dim, day, key);
DROP INDEX IF EXISTS idx_daily_dim;
