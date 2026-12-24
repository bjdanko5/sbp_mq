# Синхронизация графа знаний — workflow агента (MCP light-режим)

Действует с 24.12.2026. Локальный mempalace **не используется** (база очищена).
Единственный palace — на сервере **192.168.10.217** (MCP `mempalace` в
`~/.pi/agent/mcp.json` запускает `mempalace-light-mcp` по ssh `p217`).

Инструменты (только эти два, light-режим):

- `tools.mcp__mempalace__palace_query` — чтение: `FIND`, `KG <entity>`,
  `STATUS`, targets `drawers`, `kg_query`, `kg_stats`, `diary_read`.
- `tools.mcp__mempalace__palace_exec` — запись: actions `kg_add`,
  `kg_supersede`, `kg_invalidate`, `add_drawer`, `update_drawer`,
  `delete_drawer` (плюс `mine`, `sync`, `diary_write`, …).

## Шаг 1. Сформировать план

```bash
cd /var/www/html/sbp_mq_dev && python3 sync_kg.py
```

Скрипт (AST-извлечение `kg_scanner.py` + курируемый `CHECK_KG.py`) диффит
факты против `.kg_triples_state.json` / `.kg_drawers_state.json` и пишет
`.kg_sync_plan.json`:

```json
{
  "wing": "sbp_mq",
  "kg": {
    "add":       [[subject, predicate, object], ...],
    "supersede": [[subject, predicate, old_object, new_object], ...],
    "invalidate":[[subject, predicate, object], ...]
  },
  "drawers": {
    "upsert": [{"key", "room", "content", "digest", "prev_drawer_id"}],
    "delete": [{"key", "prev_drawer_id"}]
  },
  "triples_desired": [[subject, predicate, object], ...],
  "stats": {...}
}
```

Значения KG обрезаются до 128 символов (`mempalace MAX_NAME_LENGTH`).

## Шаг 2. Применить KG-план (palace_exec)

Выполнять в codemode батчами (по ~50 ops на вызов), фильтруя ошибки.
`kg_add` идемпотентен: дубль возвращает существующий `triple_id`
(no-op), поэтому повторный запуск безопасен.

```js
// @options: {"max_output_tokens": 800, "timeout_ms": 300000}
// План > 50 КБ — читать через tools.bash (tools.read обрезывает):
const { output } = await tools.bash({ command: "cat /var/www/html/sbp_mq_dev/.kg_sync_plan.json" });
const plan = JSON.parse(output);
const errors = [];
for (const [s, p, o] of plan.kg.add) {
  const r = await tools.mcp__mempalace__palace_exec({
    action: "kg_add", subject: s, predicate: p, object: o
  });
  const txt = r?.content?.[0]?.text || "";
  if (!txt.includes('"success": true') && !txt.includes('"success":true')) errors.push([s, p, o, txt.slice(0, 100)]);
}
return { added: plan.kg.add.length - errors.length, errors: errors.slice(0, 5) };
```

Замерено 24.12.2026: ~10 мс на вызов (прогретое ssh-соединение),
710 ops ≈ 20 с последовательно.

Аналогично:
- `kg_supersede`: `{action: "kg_supersede", subject, predicate, old_object, new_object}`
- `kg_invalidate`: `{action: "kg_invalidate", subject, predicate, object}`

## Шаг 3. Drawer'ы (add/update/delete)

1. Списать существующие drawer'ы по rooms (пагинация `offset`/`limit`):

```js
const r = await tools.mcp__mempalace__palace_query({
  command: "", target: "drawers", wing: "sbp_mq", room: "code_modules", limit: 100, offset: 0
});
// -> { drawers: [{ drawer_id, wing, room, content_preview, ... }], total, count }
```

2. Сопоставить по префиксу `content`:
   - `mod:<name>` → контент начинается с `Модуль sbp_mq: <name>`
   - `routes:<path>` → контент начинается с `FastAPI эндпоинты файла <path>`
3. Найден → `palace_exec {action: "update_drawer", drawer_id: <удалённый id>, content, wing, room}`;
   не найден → `{action: "add_drawer", content, wing, room}`.
   `prev_drawer_id` из стейта может указывать на старую (локальную) базу —
   id всегда брать из удалённого запроса, не из стейта.
4. `delete` — удалить drawer'ы по удалённым id (или по сопоставлению контента).

## Шаг 4. Обновить стейт-файлы (после успешного применения)

- `.kg_triples_state.json` — полный список desired-троек:
  `plan.triples_desired` (формат: массив `[subject, predicate, object]`).
- `.kg_drawers_state.json` — `{key: {drawer_id, hash, room}}`, где
  `drawer_id` — **удалённый** id из шага 3, `hash` — из плана (`digest`).

## Шаг 5. Проверка

```js
await tools.mcp__mempalace__palace_query({ command: "KG sbp_mq" });
await tools.mcp__mempalace__palace_query({ command: "", target: "kg_stats" });
await tools.mcp__mempalace__palace_query({ command: "", target: "drawers", wing: "sbp_mq", room: "code_modules", limit: 30 });
// ожидание: 5 drawer в code_modules, 16 в api_routes
```

## Проверенные факты (24.12.2026)

- `palace_exec` schema: `mcp_light_server.LIGHT_TOOLS` (actions из п.2 выше).
- `kg_add` → `tools_kg.tool_kg_add` → `knowledge_graph.add_triple`:
  дубль (тот же subject/predicate/object, ещё валидный) возвращает существующий id.
- `kg_query` возвращает `{entity, active_facts, historical_facts, future_facts, count}`;
  факты KG не привязаны к wing/room.
- `target: drawers` возвращает `content_preview` — сопоставление только по префиксу.
- На p217 нет чекаута проекта → `palace_exec action: mine` для этого проекта
  неприменим; извлечение всегда локальное (`sync_kg.py`), доставка через MCP.