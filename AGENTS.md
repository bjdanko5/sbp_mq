**ПЕРВОЕ ДЕЙСТВИЕ В СЕССИИ:** выполни блок `Warm-start` ниже, прежде чем отвечать на любой запрос.

## Общие правила агента
Общие правила (стиль, tool priority, UTF-8, codemode, анти-цикл) загружаются из palace через warm start:
`tools.mcp__mempalace__palace_query({ command: 'FIND "agent rules style tool priority encoding" IN agent/rules LIMIT 5' })` и `tools.mcp__mempalace__palace_query({ command: 'KG agent' })`. 
Не дублировать здесь — источник истины в palace (`agent/rules`).

## Warm-start (молча, один codemode-блок)
javascript
// @options: {"max_output_tokens": 600}
const [rules, kg] = await Promise.all([
  tools.mcp__mempalace__palace_query({
    command: 'FIND "agent rules style tool priority encoding" IN agent/rules LIMIT 5'
  }),
  tools.mcp__mempalace__palace_query({
    command: 'KG agent'
  })
]);

const hits = rules?.content?.[0]?.text ? JSON.parse(rules.content[0].text)?.results : [];
const facts = kg?.content?.[0]?.text ? JSON.parse(kg.content[0].text)?.facts : [];

return {
  rules: hits.map(h => h.text),
  facts: facts.map(f => `${f.predicate} -> ${f.object}`)
};

## Проектные правила (sbp_mq)
## Локальная специфика
Прочитай AGENTS.local.md

### LSP
После правки .py — `sleep 2` через bash перед `lsp_diagnostics`.

После bash с перенаправлением удаляй файлы nul, если созданы.

### MemPalace MCP (проектный)
`wing = "sbp_mq"`, `agent_name = "pi"`.

Поиск и граф — через `codemode` с фильтрацией (`tools.mcp__mempalace__palace_query`), короткий точный DSL-запрос:

`FIND "<запрос>" IN sbp_mq LIMIT 5`

`KG <сущность>`

Дневник агента (`agent_name: "pi"`):

Чтение: `tools.mcp__mempalace__palace_query({ target: "diary_read", agent_name: "pi", query: "<запрос>" })`
(НЕ `diary_search` — этот target даёт ошибку «unknown target»; проверено живым вызовом)

Запись (первые 60 символов латиницей): `tools.mcp__mempalace__palace_exec({ action: "diary_write", agent_name: "pi", entry: "<текст>" })`
(ключ `action`, не `target`; опционально `topic`, по умолчанию «general»)

### Синхронизация графа
Массовая: обнови `sbp_mq/CHECK_KG.py` и выполни: `cd sbp_mq && python sync_kg.py`

Разовая: `cd sbp_mq && mempalace mine .`

### Поиск в файлах (только если LSP и palace не дали ответа)
bash
rg --type py -g '!{.venv,pycache,.git}' "pattern"

