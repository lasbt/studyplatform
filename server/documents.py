import re
import unicodedata
from collections import defaultdict


IGNORED_WORDS = {
    "apostila", "apostilas", "aula", "aulas", "arquivo", "com", "da", "das", "de",
    "do", "dos", "exercicio", "exercicios", "lista", "material", "pdf", "questao",
    "questoes", "resolucao", "teoria", "video", "videoaula",
}


def _words(title: str) -> set[str]:
    value = unicodedata.normalize("NFKD", title.lower())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return {
        word for word in re.findall(r"[a-z0-9]{3,}", value)
        if word not in IGNORED_WORDS and not word.isdigit()
    }


def _number(title: str):
    match = re.search(r"\b(?:aulas?|listas?)\s*0*(\d{1,3})\b", title, re.I)
    if not match:
        match = re.match(r"\s*0*(\d{1,3})\s*[.)\-–]", title)
    return int(match.group(1)) if match else None


def clean_course_documents(course: dict) -> list[dict]:
    seen, documents = set(), []
    for module in course.get("modulos", []):
        for item in module.get("aulas", []):
            if item.get("tipo") != "pdf":
                continue
            try:
                message_id = int(item["msg_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if message_id <= 0 or message_id in seen:
                continue
            title = re.sub(r"\.pdf$", "", str(item.get("titulo") or ""), flags=re.I)
            title = re.sub(r"\s+", " ", title.replace("_", " ")).strip() or "Apostila"
            try:
                size = max(0, int(item.get("tamanho") or 0))
            except (TypeError, ValueError):
                size = 0
            documents.append({
                "msg_id": message_id,
                "titulo": title,
                "mime": "application/pdf",
                "tamanho": size,
                "tipo": "pdf",
            })
            seen.add(message_id)
    return sorted(documents, key=lambda document: document["msg_id"])


def link_documents(videos: list[dict], documents: list[dict]) -> None:
    words_by_video = [_words(video["titulo"]) for video in videos]
    numbered, by_word = defaultdict(set), defaultdict(set)
    for index, video in enumerate(videos):
        if video.get("num") is not None:
            numbered[video["num"]].add(index)
        for word in words_by_video[index]:
            by_word[word].add(index)
    for document in documents:
        document_words = _words(document["titulo"])
        document_number = _number(document["titulo"])
        candidates = set(numbered.get(document_number, set())) if document_number is not None else set()
        if not candidates:
            for word in document_words:
                candidates.update(by_word[word])
        best, best_score = None, 0.0
        for index in sorted(candidates):
            video = videos[index]
            video_words = words_by_video[index]
            shared = len(document_words & video_words)
            denominator = min(len(document_words), len(video_words))
            score = shared / denominator if denominator else 0.0
            if document_number is not None and video.get("num") == document_number:
                score = max(score, 0.6)
            if score > best_score or (
                score == best_score and best and
                abs(video["msg_id"] - document["msg_id"]) < abs(best["msg_id"] - document["msg_id"])
            ):
                best, best_score = video, score
        if best and best_score >= 0.3:
            best.setdefault("apostilas", []).append({
                "msg_id": document["msg_id"],
                "titulo": document["titulo"],
            })
