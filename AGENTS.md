# AGENTS.md — sbp_mq (PROD)

Прод-репозиторий sbp_mq (git `main`). DEV — worktree `/var/www/html/sbp_mq_dev`
(ветка `dev`); основные правки выполняются в DEV. Проектные правила —
`/var/www/html/sbp_mq_dev/AGENTS.md` (+ `AGENTS.local.md`).
Общие правила, операционные правила, флоу-триггер и palace-контракт — в глобальном
слое (репо bjdanko5/agent-rule → ~/.pi/agent/AGENTS.md).

### Память — параметры проекта
- wing: `sbp_mq` (общий с DEV); комнаты: modules, documentation, sh_dev, sh_common,
  sh_prod, api_routes, code_modules, backend, data, general, templates, static, logs.
- автоматизация KG в этом репозитории нет — эталон фактов и синхронизация живут в
  `sbp_mq_dev` (`sync_kg.py` + `docs/kg_sync_workflow.md`); факты доставляет агент
  через `palace_exec`.
