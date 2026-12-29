# AGENTS.md — sbp_mq_dev

Общие правила, операционные правила, флоу-триггер и palace-контракт — в глобальном
слое (репо bjdanko5/agent-rule → ~/.pi/agent/AGENTS.md). Здесь — только специфика
проекта. Не дублировать общее.

## Локальная специфика
Прочитай `AGENTS.local.md`.

### Память — параметры проекта
- wing: `sbp_mq` (общий с прод `/var/www/html/sbp_mq`); `agent_name: "pi"`.
- комнаты: modules, documentation, sh_dev, sh_common, sh_prod, api_routes,
  code_modules, backend, data, general, templates, static, logs.
- автоматизация KG: `python3 sync_kg.py` → `.kg_sync_plan.json` (дифф против
  `.kg_triples_state.json` / `.kg_drawers_state.json`; обрезка до 128 симв.);
  применение по `docs/kg_sync_workflow.md` (источник фактов: `CHECK_KG.py` +
  `kg_scanner.py` AST); после успеха обнови стейт-файлы.
