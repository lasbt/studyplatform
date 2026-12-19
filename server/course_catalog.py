import re
import unicodedata


GENERIC_SECTIONS = {"", "aulas", "videoaulas", "materiais", "materiais (pdf)"}


def nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value or "").strip()


def course_meta_from_title(title: str) -> dict:
    title = nfc(title)
    year = ""
    match = re.search(r"\((\d{4})\)\s*$", title)
    if match:
        year, title = match.group(1), title[:match.start()].strip()
    subject, teacher = title, ""
    if "-" in title:
        subject, teacher = (part.strip() for part in title.split("-", 1))
    return {"materia": subject or title, "professor": teacher, "ano": year}


def _integer(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _clean_title(value: str) -> tuple[str, int | None]:
    title = nfc(value)
    title = re.sub(r"\.(?:mp4|mkv|webm|mov|avi)$", "", title, flags=re.I)
    title = title.replace("_", " ")
    title = re.sub(r"^\s*@[\w]+\s*[-–:]?\s*", "", title)
    number = None
    match = re.match(r"^\s*(\d{1,3})\s*[.)\-–]\s*(.*)$", title)
    if match:
        number, title = int(match.group(1)), match.group(2)
    else:
        match = re.match(r"^\s*F(\d{1,3})\s+(.*)$", title, flags=re.I)
        if match:
            number, title = int(match.group(1)), match.group(2)
    title = re.sub(r"^\s*videoaulas?\s*[-–:]\s*", "", title, flags=re.I)
    return re.sub(r"\s+", " ", title).strip(" -–") or "Sem título", number


def clean_course_items(course: dict) -> list[dict]:
    course_id = str(course.get("id", ""))
    seen: set[int] = set()
    items = []
    for module in course.get("modulos", []):
        module_name = nfc(module.get("nome") or module.get("titulo") or "")
        for lesson in module.get("aulas", []):
            if lesson.get("tipo") != "video":
                continue
            try:
                message_id = int(lesson["msg_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if message_id <= 0 or message_id in seen:
                continue
            mime = str(lesson.get("mime") or "")
            if mime and not mime.startswith("video/"):
                continue
            title, number = _clean_title(lesson.get("titulo") or "")
            duration = _integer(lesson.get("duracao"))
            if mime == "video/webm" or title.lower() == "sticker" or 0 < duration < 6:
                continue
            section = nfc(lesson.get("modulo") or module_name)
            if section.lower() in GENERIC_SECTIONS:
                section = ""
            item = {
                "id": f"{course_id}:{message_id}",
                "msg_id": message_id,
                "tipo": "video",
                "titulo": title,
                "mime": mime or "video/mp4",
                "duracao": duration,
                "tamanho": _integer(lesson.get("tamanho")),
            }
            if section:
                item["secao"] = section
            if number is not None:
                item["num"] = number
            seen.add(message_id)
            items.append(item)
    return sorted(items, key=lambda item: item["msg_id"])


def organize_course(course: dict, items: list[dict], chat_id: int) -> dict:
    groups = [
        {"titulo": f"Aulas {start + 1}–{min(start + 50, len(items))}",
         "inicio": start, "fim": min(start + 50, len(items))}
        for start in range(0, len(items), 50)
    ]
    return {
        "id": str(course["id"]),
        "titulo": nfc(course.get("titulo") or f"Curso {course['id']}"),
        **course_meta_from_title(course.get("titulo") or ""),
        "chat": chat_id,
        "itens": items,
        "grupos": groups,
        "total_videos": len(items),
    }
