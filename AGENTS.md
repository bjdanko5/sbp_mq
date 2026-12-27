**ПЕРВОЕ ДЕЙСТВИЕ В СЕССИИ:** выполни блок `Warm-start` ниже, прежде чем отвечать на любой запрос.

## Общие правила агента
Общие правила (стиль, tool priority, UTF-8, codemode, анти-цикл) загружаются из palace через warm start:
`tools.mcp__mempalace__palace_query({ command: 'FIND "agent rules style tool priority encoding" IN agent/rules LIMIT 5' })` и `tools.mcp__mempalace__palace_query({ command: 'KG agent' })`. 
Не дублировать здесь — источник истины в palace (`agent/rules`).

## Warm-start (молча, один codemode-блок)
```javascript
// @options: {"max_output_tokens": 600}
const settled = await Promise.allSettled([
  tools.mcp__mempalace__palace_query({
    command: 'FIND "agent rules style tool priority encoding" IN agent/rules LIMIT 5'
  }),
  tools.mcp__mempalace__palace_query({
    command: 'KG agent'
  })
]);
const [rulesR, kgR] = settled;
if (rulesR.status === 'rejected' && kgR.status === 'rejected') {
  return {
    warmStart: 'FAILED',
    note: 'palace недоступен (217/ssh/MCP) — действуй по fallback-разделам этого AGENTS.md («Память», правила проекта); после починки palace повтори warm-start',
    errors: [String(rulesR.reason).slice(0, 150), String(kgR.reason).slice(0, 150)]
  };
}
const parse = r => (r?.content?.[0]?.text ? JSON.parse(r.content[0].text) : {});
const hits = rulesR.status === 'fulfilled' ? (parse(rulesR.value).results ?? []) : [];
const facts = kgR.status === 'fulfilled' ? (parse(kgR.value).facts ?? []) : [];
return {
  warmStart: (rulesR.status === 'fulfilled' && kgR.status === 'fulfilled') ? 'OK' : 'PARTIAL',
  rules: hits.map(h => h.text),
  facts: facts.map(f => `${f.predicate} -> ${f.object}`)
};
```

## Проектные правила (sbp_mq)
## Локальная специфика
Прочитай AGENTS.local.md

### LSP
После правки .py — `sleep 2` через bash перед `lsp_diagnostics`.

После bash с перенаправлением удаляй файлы nul, если созданы.

### Скриншоты — нужен только текст
Не пастить в чат: картинка остаётся в транскрипте, vision-токены (~1–2K за 1080p) платятся на каждом запросе сессии. Дать агенту путь к файлу → `~/.local/bin/ocr-gate <file>` (tesseract rus+eng + предобработка gray+bin + 2x-апскейл для мелких + авто-проверка уверенности; установлен на 130 и 217): exit 0 → текст в выводе, готово; exit 1 / status=LOW → fallback: отправить картинку модели один раз, текст сохранить в файл/drawer. Порог уверенности: 75 (второй аргумент — свой).

### Флоу агентов
По триггеру «Дальше флоу» / «Старт флоу» / «Флоу <N>» — прочитать
`docs/agent_flows.md` и следовать ему (Флоу 0 планирование / Флоу 1 исполнение).
Без триггера документ не читать.

### Память — MemPalace MCP (light-режим, сервер 192.168.10.217)

> **FALLBACK-бэкап** (решение Бориса, 26.12.2026): раздел намеренно дублирует palace `agent/rules` — страховка при недоступности palace (217/ssh/MCP). Штатный источник истины — palace (warm-start); если warm-start упал (FAILED) — действуй по этому разделу. Дедупликацию не делать.

Единый контракт памяти для всех проектов на 192.168.10.130 (синхронизирован 24.12.2026).
MCP `mempalace` (`~/.pi/agent/mcp.json`) запускает `mempalace-light-mcp` по ssh `p217` —
единый palace для всех проектов. Локальный mempalace НЕ используется (локальная база
очищена 24.12.2026): CLI `mempalace mine/sync` не запускать — только MCP-инструменты.

**Запросы** (codemode, фильтрация вывода перед return):
- Поиск: `palace_query({ command: 'FIND "<запрос>" IN <WING> LIMIT 5' })`
- Граф: `palace_query({ command: 'KG <сущность>' })`
- Статус / комнаты: `palace_query({ command: 'STATUS' })`, `palace_query({ target: 'rooms' })`

**Дневник агента** (`agent_name: "pi"`; синтаксис проверен живьём 24.12.2026):
- Последние записи: `palace_query({ target: 'diary_read', agent_name: 'pi', last_n: 5 })`
- По запросу: `palace_query({ target: 'diary_read', agent_name: 'pi', query: '<запрос>' })`
- Запись (первые 60 символов латиницей): `palace_exec({ action: 'diary_write', agent_name: 'pi', topic: '<тема>', entry: '<текст>' })`
- НЕ `diary_search` — этот target даёт ошибку «unknown target».
- Итоги сессий записываются в дневник (room `diary`).

**Граф знаний** — запись только через `palace_exec`:
- `kg_add` идемпотентен (дубль = no-op), `kg_supersede`, `kg_invalidate`;
  drawer'ы — `add_drawer` / `update_drawer` / `delete_drawer`.
- Значения subject/predicate/object — не длиннее 128 символов (`MAX_NAME_LENGTH`).
- Массовые drawer'ы (исходники/доки) обновлять точечно через `palace_exec` при
  изменении файлов; `mempalace mine` не использовать (на p217 нет чекаута проектов).

**Параметры проекта:**
- wing: `sbp_mq` (общий с прод `/var/www/html/sbp_mq`); `agent_name: "pi"`
- комнаты: modules, documentation, sh_dev, sh_common, sh_prod, api_routes,
  code_modules, backend, data, general, templates, static, logs
- автоматизация KG: `python3 sync_kg.py` → `.kg_sync_plan.json` (дифф против
  `.kg_triples_state.json` / `.kg_drawers_state.json`; обрезка до 128 симв.);
  применение по `docs/kg_sync_workflow.md` (источник фактов: `CHECK_KG.py` +
  `kg_scanner.py` AST); после успеха обнови стейт-файлы.

### Поиск в файлах (только если LSP и palace не дали ответа)
bash
rg --type py -g '!{.venv,pycache,.git}' "pattern"

