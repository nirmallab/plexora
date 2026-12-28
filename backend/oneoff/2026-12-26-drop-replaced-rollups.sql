-- Run once the replay queue is empty and the console's numbers look right.
-- Nothing reads or writes these tables since 2026-12-26; the first three were
-- replaced by the fact tables and the rest by the rollup_*_day tables, which
-- carry a traffic class. daily_installs stays: erase and retention cover it.
DROP TABLE IF EXISTS daily_usage;
DROP TABLE IF EXISTS version_usage;
DROP TABLE IF EXISTS feature_usage;
DROP TABLE IF EXISTS plugin_usage;
DROP TABLE IF EXISTS function_usage;
DROP TABLE IF EXISTS capability_usage;
DROP TABLE IF EXISTS capability_transitions;
DROP TABLE IF EXISTS modality_usage;
DROP TABLE IF EXISTS data_scale_usage;
DROP TABLE IF EXISTS performance_rollups;
DROP TABLE IF EXISTS error_daily;
