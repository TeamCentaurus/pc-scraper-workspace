---
name: task
description: Ejecuta una tarea de TASK.md del scraper de punta a punta (leer spec → tests → implementar → pytest → revisar → actualizar TASK.md y el diccionario de datos). Usar cuando el usuario diga "/task SC-0xx" o "sigamos con la próxima tarea".
argument-hint: "<SC-ID> [SC-ID ...]   (vacío = próxima tarea pendiente)"
disable-model-invocation: true
---

# /task — ejecutar tareas de TASK.md (scraper)

Argumentos: `$ARGUMENTS` (uno o más IDs, p. ej. `SC-003`). Si está vacío, toma la primera pendiente del plan.

## 1. Preparar

1. Lee la tarea en `TASK.md`: "Spec", "Done when" y si tiene `❓` sin resolver.
2. Si tiene spec, léela en `../compufinder-workspace/specs/scraper/`. **Si no está `aprobada`, detente** y muéstrale al dueño las `❓` para que las responda.
3. Lee el contrato con el backend (`../compufinder-workspace/docs/contrato-scraper.md`) si la tarea toca datos.
4. Marca la tarea en progreso (`[~]`) en `TASK.md`.

## 2. Implementar

- Una tarea: directamente o con el subagente `scraper-implementer`.
- Tests primero, desde la spec (`test_e1_…`, `test_b2_…`), con HTML guardado. Sin red.

## 3. Verificar

```bash
uv run pytest
```

Después, subagente `scraper-reviewer` sobre el diff. Corregir lo bloqueante.

## 4. Cerrar

1. `TASK.md`: `[x]` con fecha y "pendiente de commit".
2. `README.md` §5 si cambió algún campo del diccionario de datos.
3. Proponer el commit (archivos explícitos e IDs). En agent teams el commit lo hace el lead con aprobación del dueño (ADR 0015, ajuste 2026-12-17); en una sesión solo de este repo, Claude commitea con aprobación explícita del dueño. El push lo hace el lead.
