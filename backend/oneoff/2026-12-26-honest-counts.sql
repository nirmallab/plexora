-- Run once after schema.sql (README.md, "Migrating"). Safe to run again: it
-- only inserts what is missing.

-- 1. The versions that were released, from this repository's release tags
--    (v0.0.24 to v0.0.75) and from the commits that published a version to the
--    website alone (0.0.37 to 0.0.59, untagged). 0.0.60 and 0.0.61 have a
--    version commit but no tag and no word of being published: they are listed
--    so that a user of one is not taken for a developer. Later versions are registered
--    with POST /admin/api/releases as they are published.
INSERT OR IGNORE INTO releases (version, released_at) VALUES
  ('0.0.24', 1790389502),
  ('0.0.28', 1791396569),
  ('0.0.30', 1793067659),
  ('0.0.31', 1793194512),
  ('0.0.32', 1793418963),
  ('0.0.33', 1793458752),
  ('0.0.35', 1793496193),
  ('0.0.36', 1793539886),
  ('0.0.37', 1794096584),
  ('0.0.38', 1794174591),
  ('0.0.39', 1794174995),
  ('0.0.40', 1794179670),
  ('0.0.41', 1794185204),
  ('0.0.42', 1794222798),
  ('0.0.43', 1794240641),
  ('0.0.44', 1794259025),
  ('0.0.45', 1794272060),
  ('0.0.46', 1794278650),
  ('0.0.47', 1794286950),
  ('0.0.48', 1794289874),
  ('0.0.49', 1794344323),
  ('0.0.50', 1794405480),
  ('0.0.51', 1794436154),
  ('0.0.52', 1794449875),
  ('0.0.53', 1794456957),
  ('0.0.54', 1794520528),
  ('0.0.55', 1794669855),
  ('0.0.56', 1794720214),
  ('0.0.57', 1794783315),
  ('0.0.58', 1794784415),
  ('0.0.59', 1794805831),
  ('0.0.60', 1795779652),
  ('0.0.61', 1795873897),
  ('0.0.62', 1796671711),
  ('0.0.63', 1796700135),
  ('0.0.64', 1796927909),
  ('0.0.65', 1796975070),
  ('0.0.66', 1797259683),
  ('0.0.67', 1797313645),
  ('0.0.68', 1797394568),
  ('0.0.69', 1797439871),
  ('0.0.70', 1797482765),
  ('0.0.71', 1797629346),
  ('0.0.72', 1797790575),
  ('0.0.73', 1797865355),
  ('0.0.74', 1797951186),
  ('0.0.75', 1797995490);

-- 2. What earlier folds already know of an install: seen on two days or more is
--    not ephemeral. Datasets and input are found by the replay below.
INSERT OR IGNORE INTO install_traffic (install_id, ephemeral, updated_day)
  SELECT install_id, 0, COALESCE(last_active_day, '') FROM installs WHERE days_active >= 2;

-- 3. Every past day that still has raw batches or an archive is folded again.
--    The cron works through them after its daily steps, about three ticks a day.
INSERT OR IGNORE INTO replay_queue (day, requested)
  SELECT period, unixepoch() FROM archives WHERE kind = 'daily' AND deleted_at IS NULL
  UNION
  SELECT day, unixepoch() FROM batches WHERE day < date('now');
