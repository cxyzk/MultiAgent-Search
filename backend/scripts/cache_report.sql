-- Per-session, per-agent cache reuse. Round counts calls within one task and agent.
-- Pass the account ID using psql -v owner_id=... -f scripts/cache_report.sql
WITH calls AS (
    SELECT session_id, agent_name, model, prompt_tokens, cache_hit_tokens,
           row_number() OVER (PARTITION BY task_id, agent_name ORDER BY id) AS call_round
    FROM llm_calls
    WHERE owner_id = :'owner_id' AND task_id IS NOT NULL AND status = 'success'
)
SELECT session_id, agent_name, model, call_round, count(*) AS calls,
       sum(prompt_tokens) AS input_tokens, sum(cache_hit_tokens) AS hits,
       sum(prompt_tokens - cache_hit_tokens) AS misses,
       round(100.0 * sum(cache_hit_tokens) / nullif(sum(prompt_tokens), 0), 1) AS hit_pct
FROM calls
GROUP BY GROUPING SETS ((session_id, agent_name, model, call_round), (agent_name, model), ())
ORDER BY session_id NULLS FIRST, agent_name NULLS FIRST, model, call_round;

WITH requests AS (
    SELECT agent_name, call_id, bool_or(status = 'success') AS succeeded,
           bool_or(attempt = 1 AND status = 'success') AS first_ok, max(attempt) AS attempts
    FROM llm_calls WHERE owner_id = :'owner_id' AND call_id IS NOT NULL
    GROUP BY agent_name, call_id
)
SELECT agent_name, count(*) AS requests, round(100 * avg(first_ok::int), 1) AS first_success_pct,
       round(100 * avg(succeeded::int), 1) AS success_pct,
       count(*) FILTER (WHERE attempts > 1) AS retried,
       count(*) FILTER (WHERE attempts > 1 AND succeeded) AS recovered
FROM requests GROUP BY agent_name;
