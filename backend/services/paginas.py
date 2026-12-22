"""Limites e ordenação da paginação de mensagens e eventos."""

CHAT_SIZE = 50
EVENT_SIZE = 20


def conversa(ticket, rows, after):
    """Primeira página e anteriores vêm em ordem decrescente. Novas vêm em ordem crescente."""
    messages = rows[:CHAT_SIZE]
    if after:
        ticket["hasNewer"] = len(rows) > CHAT_SIZE
    else:
        messages.reverse()
        ticket["olderCursor"] = messages[0]["id"] if len(rows) > CHAT_SIZE else None
    ticket["messages"] = messages


def eventos(ticket, messages, changes):
    """Desempate por tipo e ID numérico, inclusive para horários idênticos."""
    events = [dict(m, key="m:" + m["id"]) for m in messages]
    events.extend(dict(e, key=f"s:{e['version']}") for e in changes)
    events.sort(key=lambda e: (e["createdAt"], "id" in e, int(e.get("id") or e["version"])),
                reverse=True)
    events.append({"key": "opening", "author": ticket["owner"], "createdAt": ticket["createdAt"]})
    ticket["events"] = events[:EVENT_SIZE]
    ticket["olderCursor"] = events[EVENT_SIZE - 1]["key"] if len(events) > EVENT_SIZE else None
