"""Built-in command matching, used only when no AI provider can be reached.

It covers the everyday commands so the assistant stays useful offline. It never
pretends to converse: anything it doesn't recognise returns None.
"""

from __future__ import annotations

import re

_POLITE = re.compile(
    r"^(?:(?:please|can you|could you|would you|will you|i want you to|i'd like you to|i need you to|go ahead and|just)"
    r"\s+)+|\s+(?:please|for me|now|right now|thanks|thank you)$")
_UNITS = {"second": 1 / 60, "minute": 1, "hour": 60, "day": 1440}
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
            "thirty": 30, "half an": 0.5}
_KINDS = {"pdf": "pdf", "picture": "image", "photo": "image", "image": "image", "video": "video", "song": "audio",
          "spreadsheet": "spreadsheet", "presentation": "presentation", "document": "document", "folder": "folder",
          "project": "project", "file": ""}


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text.lower().strip()).strip(" .?!,")
    previous = None
    while previous != text:
        previous, text = text, _POLITE.sub("", text).strip(" .?!,")
    return text


def parse(text: str) -> tuple[str, dict] | None:
    original, said = text.strip().rstrip(".?!"), _clean(text)

    if re.search(r"\b(what(?:'s| is)?|tell me|current)\b.*\b(time|date|day is it)\b|^(time|date)$", said):
        return "get_time", {}
    if "battery" in said:
        return "battery_status", {}
    if re.search(r"\b(cpu|ram|memory usage|system (status|info\w*)|how is my (computer|pc))\b", said):
        return "system_status", {}
    if re.search(r"\b(take|capture|grab)\b.*\bscreen ?shot\b|^screen ?shot$", said):
        return "take_screenshot", {}
    if re.search(r"\b(read|what(?:'s| is) (?:on|in))\b.*\bclipboard\b", said):
        return "read_clipboard", {}
    if re.search(r"^lock (my |the )?(computer|pc|screen|laptop)$", said):
        return "run_system_command", {"command": "lock_screen"}
    if match := re.search(r"^(shut ?down|restart|reboot|sleep)( (my |the )?(computer|pc|laptop))?$", said):
        word = match.group(1).replace(" ", "")
        return "run_system_command", {"command": {"shutdown": "shut_down", "sleep": "sleep"}.get(word, "restart")}
    if match := re.search(r"\b(?:weather|temperature|forecast)\b(?:.*?\b(?:in|for|at)\s+(.+))?", said):
        place = re.sub(r"\b(today|tomorrow|right now|this week)\b", "", match.group(1) or "").strip()
        return "get_weather", {"place": place}
    if re.search(r"^undo\b", said):
        return "undo_file_change", {}
    if match := re.search(r"^(mute|unmute|pause|play|next|previous|skip)(?: (?:the )?(?:music|song|track|sound|audio))?$",
                          said):
        action = {"unmute": "mute", "pause": "play_pause", "play": "play_pause", "skip": "next"}
        return "media_control", {"action": action.get(match.group(1), match.group(1))}
    if match := re.search(r"\b(?:turn |volume )?(up|down)\b(?: the)?(?: volume)?$", said):
        if "volume" in said:
            return "media_control", {"action": f"volume_{match.group(1)}"}

    if match := re.search(r"^remind me (?:to |about |that )?(.+?) in (half an|\w+) (second|minute|hour|day)s?$", said) or \
            re.search(r"^remind me in (half an|\w+) (second|minute|hour|day)s? (?:to |about |that )?(.+)$", said):
        first, second, third = match.groups()
        body, amount, unit = (first, second, third) if third in _UNITS else (third, first, second)
        count = _NUMBERS.get(amount, float(amount) if amount.isdigit() else 0)
        if count:
            return "create_reminder", {"text": body, "minutes_from_now": count * _UNITS[unit]}
    if re.search(r"\b(list|show|what are)\b.*\breminders\b", said):
        return "list_reminders", {}
    if match := re.search(r"^(?:make|take|create|add|write|save)(?: down)? a (?:new )?note(?: that| saying| to|:)?\s+(.+)$",
                          original, re.IGNORECASE):
        return "create_note", {"text": match.group(1)}
    if re.search(r"\b(show|read|list)\b.*\bnotes\b", said):
        return "find_notes", {}

    if match := re.search(r"\b(?:create|make|add)(?: me)? (?:a |an )?(?:new )?folder\b(.*)$", said):
        rest = match.group(1)
        name = re.search(r"\b(?:called|named)\s+(.+?)(?=\s+(?:on|in|inside)\s+(?:my|the)\b|$)", rest)
        place = re.search(r"\b(?:on|in|inside)\s+(?:my|the)\s+([\w ]+?)(?=\s+(?:called|named)\b|$)", rest)
        spoken = name.group(1) if name else "New Folder"
        cased = re.search(re.escape(spoken), original, re.IGNORECASE)
        place_name = re.sub(r"\s+folder$", "", place.group(1)) if place else "desktop"
        return "create_folder", {"name": cased.group(0) if name and cased else spoken, "location": place_name}

    if match := re.search(r"^(?:search (?:the )?(?:web|internet|google)(?: for)?|google|look up online)\s+(.+)$", said):
        return "search_web", {"query": match.group(1)}
    if match := re.search(r"^search (?:for )?(?:information|info) (?:about|on)\s+(.+)$", said):
        return "look_up", {"query": match.group(1)}

    if match := re.search(r"^(?:find|search for|search|locate|look for|where is|where's|show me)\s+(.+)$", said):
        phrase = match.group(1)
        kind = next((k for word, k in _KINDS.items() if re.search(rf"\b{word}s?\b", phrase)), "")
        latest = bool(re.search(r"\b(latest|last|newest|most recent|recent)\b", phrase))
        words = re.sub(r"\b(my|the|a|an|latest|last|newest|most|recent|called|named|all|any)\b", " ", phrase)
        words = re.sub(rf"\b({'|'.join(_KINDS)})s?\b", " ", words)
        return "search_files", {"query": " ".join(words.split()), "kind": kind, "newest_first": latest}

    if match := re.search(r"^(close|quit|exit)\s+(.+)$", said):
        return "close_application", {"name": match.group(2)}
    if match := re.search(r"^(minimi[sz]e|maximi[sz]e|restore|focus|switch to)\s+(.+)$", said):
        action = match.group(1).replace("ise", "ize").replace("switch to", "focus")
        return "control_window", {"window": re.sub(r"^(this|the) window$", "current", match.group(2)), "action": action}
    if match := re.search(r"^(?:open|launch|start|run|go to|bring up|fire up)\s+(?:up\s+)?(.+)$", said):
        target = match.group(1)
        if re.search(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", target) and not re.search(r"\.(pdf|docx?|txt|png|jpg|xlsx?)$", target):
            return "open_website", {"url": target}
        if folder := re.search(r"^(?:my |the )?(desktop|documents|downloads|pictures|music|videos)(?: folder)?$", target):
            return "open_path", {"path": folder.group(1)}
        return "open_application", {"name": target}

    if match := re.search(r"^(?:what(?:'s| is)|calculate|work out|how much is)?\s*(.*\d.*)$", said):
        if re.search(r"\d\s*(?:[-+*/x×÷^%]|plus|minus|times|multiplied|divided|over|percent|squared|cubed|to the)|square root",
                     match.group(1)):
            return "calculate", {"expression": re.sub(r"(?<=\d)\s*x\s*(?=\d)", " * ", match.group(1))}
    return None
