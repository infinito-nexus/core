ALTER TABLE crossposter.cursors
ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT '';
