import re
import sys
import unicodedata

def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").strip()


def norm_search(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower()).strip()


def clean_desc(desc: str, title: str) -> str:
    d = nfc(desc)
    d_plain = re.sub(r"\*{1,2}(.+?)\*{1,2}", r"\1", d).strip()
    if norm_search(d_plain) == norm_search(title):
        return ""
    return d_plain



# ======================== ORGANIZAÇÃO DOS CURSOS ========================
# O cache do Telegram só separa "Aulas" e "Materiais (PDF)". Aqui reconstruímos a estrutura real:
#   1. limpeza (stickers, reenvios duplicados, títulos feios);
#   2. vínculo PDF <-> aula;
#   3. unidades/módulos (por blocos de PDFs, reinício da numeração, seções das descrições);
#   4. nomes automáticos para cada unidade.
GENERIC_MODULES = {"aulas", "materiais (pdf)", "materiais", ""}
STOP2 = {
    "de", "da", "do", "das", "dos", "e", "o", "a", "os", "as", "em", "na", "no", "nas", "nos", "um",
    "uma", "para", "por", "com", "sem", "sobre", "aula", "aulas", "parte", "pt", "roteiro", "teoria",
    "questoes", "questao", "lista", "exercicio", "exercicios", "introducao", "conceito", "conceitos",
    "modulo", "pdf", "mp4", "video", "videoaula", "dica", "como", "mais", "que", "se", "ao", "aos",
    "guia", "resumo", "resolucao", "slides", "slide", "apostila", "gabarito", "grafico", "comentada",
    "ficha", "apoio", "material", "enem", "revisao", "live",
}
_EXT_RE = re.compile(r"\.(mp4|mkv|webm|mov|avi|pdf)\s*$", re.I)
_HANDLE_RE = re.compile(r"^\s*@\w+\s*[-_–]?\s*")
_TAG_WORDS = (
    r"roteiro|teoria|quest(?:ões|oes|ão|ao)|guia|lista|resolu(?:ção|cao)(?: comentada)?|"
    r"resumo(?: gr[aá]fico)?|exerc[ií]cios?|slides?|apostila|gabarito|mapa mental|material"
)
_TAG_PREFIX = re.compile(rf"^\s*(?:{_TAG_WORDS})\s*[-–:]\s*", re.I)
_TAG_SUFFIX = re.compile(rf"\s*[-–]\s*(?:{_TAG_WORDS})(?:\s*[-–]\s*aulas?\s*\d+)?\s*$", re.I)
_GENERIC_TOPIC = re.compile(r"^(?:aulas?|parte|m[oó]dulo|live|semana)\s*\d+\s*$", re.I)
_LESSON_NUM = re.compile(r"^\s*(\d{1,3})\s*[\.\-–)]\s*(.*)$")
_F_NUM = re.compile(r"^\s*F(\d{1,3})\s+(.*)$")
_AULA_NUM_PDF = re.compile(r"aulas?\s*0*(\d{1,3})\b")


def detect_pdf_tag(titulo: str) -> str:
    t = norm_search(titulo)
    if re.match(r"^roteiro\b", t):
        return "Roteiro"
    if re.match(r"^teoria\b", t) or re.search(r"\bteoria\b", t):
        return "Teoria"
    if re.match(r"^(questoes|questao|lista|exercicios|exercicio)\b", t) or re.search(r"\b(exercicios|questoes)\b", t):
        return "Questões"
    if re.match(r"^(resolucao|gabarito)\b", t) or "resolucao" in t or "gabarito" in t:
        return "Resolução"
    if re.match(r"^(resumo|guia|slides?)\b", t):
        return "Resumo"
    if any(w in t for w in ("apostila", "caderno", "manual", "simulado")):
        return "Apostila"
    return "PDF"


def pretty_title(titulo: str, arquivo: str = "") -> str:
    t = _EXT_RE.sub("", nfc(titulo))
    t = _HANDLE_RE.sub("", t)
    if " " not in t and len(t) > 22:
        base = _HANDLE_RE.sub("", _EXT_RE.sub("", nfc(arquivo)))
        if (" " in base or "_" in base) and len(base) >= len(t) * 0.7:
            t = base
    if re.fullmatch(r"[\w\-]+", t) and ("-" in t or "_" in t):
        t = t.replace("-", " ").replace("_", " ")
        t = t[:1].upper() + t[1:]
    t = re.sub(r"\s+", " ", t.replace("_", " ")).strip(" -–")
    return t or "Sem título"


def parse_lesson(titulo: str, desc: str) -> tuple[int | None, int, str]:
    """-> (número, nível 0-5, título limpo). Aceita '1. ●●● X', '01 - X', 'F01 Videoaula - X'."""
    t = titulo
    num = None
    m = _LESSON_NUM.match(t)
    if m:
        num, t = int(m.group(1)), m.group(2)
    else:
        m = _F_NUM.match(t)
        if m:
            num, t = int(m.group(1)), m.group(2)
    nivel = 0
    m = re.match(r"^\s*([●○]+)\s*(.*)$", t)
    if m:
        nivel = min(5, m.group(1).count("●"))
        t = m.group(2)
    else:
        stars = re.search(r"([★☆]{3,5})\s*$", desc or "")
        if stars:
            nivel = stars.group(1).count("★")
    t = re.sub(r"^\s*videoaulas?\s*[-–:]\s*", "", t, flags=re.I)
    t = re.sub(r"\s*[★☆]{3,5}\s*$", "", t).strip(" -–")
    return num, nivel, (t or titulo)


def _section_from_desc(desc: str) -> str:
    m = re.search(r"\n\n([^\n]+)\n=", desc or "")
    if not m:
        return ""
    s = m.group(1)
    s = re.sub(r"^[\s\d\-–\.]+", "", s)          # "01 - ", "1-01-", "2. "
    s = re.sub(r"^[^\w]+", "", s)                 # emojis iniciais
    s = re.sub(r"^\w{0,3}\s*[｜|]\s*", "", s)    # "🟨｜"
    s = s.strip(" -–｜|")
    if s.isupper():
        s = s.capitalize()
    return s


def clean_course_items(curso: dict) -> list[dict]:
    """Lista única, ordenada por mensagem, sem lixo nem reenvios."""
    seen_msg, seen_key, out = set(), set(), []
    for mod in curso.get("modulos", []):
        mod_name = nfc(mod.get("nome") or mod.get("titulo") or "")
        for a in mod.get("aulas", []):
            try:
                mid = int(a["msg_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if mid in seen_msg:
                continue
            seen_msg.add(mid)
            tipo = "pdf" if a.get("tipo") == "pdf" else "video"
            raw_title = nfc(a.get("titulo") or "")
            mime = a.get("mime") or ""
            dur = int(a.get("duracao") or 0)
            if tipo == "video" and (mime == "video/webm" or raw_title.lower() == "sticker" or (0 < dur < 6)):
                continue
            size = int(a.get("tamanho") or 0)
            key = (tipo, raw_title, size)
            if key in seen_key and size:
                continue  # mesmo arquivo reenviado
            seen_key.add(key)
            desc = a.get("descricao") or ""
            titulo = pretty_title(raw_title, a.get("arquivo") or "")
            item = {"id": a.get("id") or f"{curso['id']}:{mid}", "msg_id": mid, "tipo": tipo,
                    "tamanho": size, "mime": mime}
            if tipo == "video":
                num, nivel, titulo = parse_lesson(titulo, desc)
                item.update(num=num, nivel=nivel, titulo=titulo, duracao=dur)
                sec = _section_from_desc(desc)
                if not sec and mod_name.lower() not in GENERIC_MODULES:
                    sec = mod_name
                if sec:
                    item["secao"] = sys.intern(sec)
            else:
                item.update(titulo=titulo, tag=detect_pdf_tag(titulo))
            out.append(item)
    out.sort(key=lambda x: x["msg_id"])
    return out


def _stems(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", norm_search(title))
    return {w[:5] for w in words if w not in STOP2 and not w.isdigit()}


def _sim(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def pdf_topic(titulo: str) -> str:
    t = re.sub(r"^\s*\d+[\.\-\s]+", "", nfc(titulo))
    t = _TAG_PREFIX.sub("", t)
    t = _TAG_SUFFIX.sub("", t)
    t = re.sub(r"\s*\(\d+\)\s*$", "", t).strip(" -–")
    if len(t) < 4 or _GENERIC_TOPIC.match(t):
        return ""
    if any(w in norm_search(t) for w in ("apostila", "caderno", "glossario", "manual", "calendario", "planner", "completo")):
        return ""
    return t


def course_meta_from_title(titulo: str) -> dict:
    """'Biologia- Ferreto (2026)' -> matéria / professor / ano."""
    t = nfc(titulo)
    ano = ""
    m = re.search(r"\((\d{4})\)\s*$", t)
    if m:
        ano, t = m.group(1), t[: m.start()].strip()
    materia, prof = t, ""
    if "-" in t:
        materia, prof = [x.strip() for x in t.split("-", 1)]
    return {"materia": materia or t, "professor": prof, "ano": ano}


def _chunk_sizes(n: int, target: int = 25) -> list[int]:
    parts = max(1, round(n / target))
    base, extra = divmod(n, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def organize_course(curso: dict, items: list[dict], chat_id: int) -> dict:
    cid = str(curso["id"])
    videos = [i for i in items if i["tipo"] == "video"]
    pdfs = [i for i in items if i["tipo"] == "pdf"]
    seq = items

    # ---------- numeração global? (permite casar "Slides - Aula 01" com a aula 1) ----------
    nums = [v["num"] for v in videos if v.get("num") is not None]
    restarts = sum(1 for a, b in zip(nums, nums[1:]) if b <= 2 and b < a)
    global_numbering = len(nums) >= 10 and restarts <= 4
    by_num: dict[int, list[dict]] = {}
    if global_numbering:
        for v in videos:
            if v.get("num") is not None:
                by_num.setdefault(v["num"], []).append(v)

    v_stems = {v["msg_id"]: _stems(v["titulo"]) for v in videos}

    # ---------- contexto de cada PDF ----------
    pos = {it["msg_id"]: k for k, it in enumerate(seq)}

    def neighbours(k: int):
        # vídeo imediatamente antes (só PDFs entre eles, no máximo 2)
        prev_v, j, gap = None, k - 1, 0
        while j >= 0 and seq[j]["tipo"] == "pdf" and gap < 2:
            j -= 1
            gap += 1
        if j >= 0 and seq[j]["tipo"] == "video":
            prev_v = seq[j]
        # run de vídeos logo depois
        j = k + 1
        while j < len(seq) and seq[j]["tipo"] == "pdf":
            j += 1
        run = []
        while j < len(seq) and seq[j]["tipo"] == "video":
            run.append(seq[j])
            j += 1
        # tamanho do bloco de PDFs que contém k
        a = k
        while a > 0 and seq[a - 1]["tipo"] == "pdf":
            a -= 1
        b = k
        while b + 1 < len(seq) and seq[b + 1]["tipo"] == "pdf":
            b += 1
        return prev_v, run, b - a + 1, (k - a == 0)

    votes_prev = votes_next = 0
    info = {}
    for p in pdfs:
        k = pos[p["msg_id"]]
        prev_v, run, run_len, _ = neighbours(k)
        ps = _stems(p["titulo"])
        sp = _sim(ps, v_stems[prev_v["msg_id"]]) if prev_v else 0.0
        sn = max((_sim(ps, v_stems[v["msg_id"]]) for v in run[:12]), default=0.0)
        info[p["msg_id"]] = (prev_v, run, run_len, ps, sp, sn)
        if sp >= 0.34 and sp > sn:
            votes_prev += 1
        elif sn >= 0.34 and sn >= sp:
            votes_next += 1
    prefer_prev = votes_prev > votes_next

    # ---------- vínculo PDF -> aulas ----------
    attached: dict[int, list[int]] = {}
    linked: set[int] = set()

    def attach(v: dict, p: dict):
        lst = attached.setdefault(v["msg_id"], [])
        if p["msg_id"] not in lst and len(lst) < 14:
            lst.append(p["msg_id"])
            linked.add(p["msg_id"])

    for p in pdfs:
        prev_v, run, run_len, ps, sp, sn = info[p["msg_id"]]
        if global_numbering:
            m = _AULA_NUM_PDF.search(norm_search(p["titulo"]))
            if m and int(m.group(1)) in by_num:
                for v in by_num[int(m.group(1))][:2]:
                    attach(v, p)
                continue
        best = max(sp, sn)
        if best >= 0.34:
            if sp >= sn and prev_v:
                attach(prev_v, p)
            else:
                for v in run[:12]:
                    if _sim(ps, v_stems[v["msg_id"]]) >= max(0.34, sn * 0.75):
                        attach(v, p)
            continue
        if run_len == 1 and prev_v and run and prefer_prev:
            attach(prev_v, p)        # padrão "vídeo, depois o PDF dele"
        elif run and run_len <= 12 and len(run) <= 25:
            for v in run:
                attach(v, p)         # bloco: PDFs da unidade valem para todas as aulas dela
        elif prev_v and not run and run_len <= 3:
            attach(prev_v, p)

    # seções vindas de descrição/módulo só valem se agrupam mais de uma aula
    sec_count: dict[str, int] = {}
    for v in videos:
        if v.get("secao"):
            sec_count[v["secao"]] = sec_count.get(v["secao"], 0) + 1
    for v in videos:
        if v.get("secao") and sec_count[v["secao"]] < 2:
            v.pop("secao")

    # ---------- unidades (grupos de aulas) ----------
    groups: list[dict] = []   # {"titulo", "videos": [...], "explicit": bool, "pdfs": [...]}
    pdf_run: list[dict] = []
    cur: dict | None = None
    prev_video = None
    for it in seq:
        if it["tipo"] == "pdf":
            pdf_run.append(it)
            continue
        boundary = cur is None
        if cur is not None and prev_video is not None:
            if it.get("secao") != prev_video.get("secao"):
                boundary = True
            elif len(pdf_run) >= 2:
                boundary = True
            elif (it.get("num") is not None and prev_video.get("num") is not None
                  and it["num"] <= 2 and it["num"] < prev_video["num"]):
                boundary = True
        if boundary:
            cur = {"titulo": it.get("secao", ""), "explicit": bool(it.get("secao")), "videos": [], "pdfs": list(pdf_run)}
            groups.append(cur)
        pdf_run = []
        cur["videos"].append(it)
        prev_video = it

    # nomes pelos PDFs da unidade (só PDFs realmente vinculados e blocos pequenos)
    for g in groups:
        if g["titulo"] or len(g["pdfs"]) > 12 or prefer_prev:
            continue
        cnt: dict[str, int] = {}
        for p in g["pdfs"]:
            if p["msg_id"] not in linked:
                continue
            tp = pdf_topic(p["titulo"])
            if tp:
                cnt[tp] = cnt.get(tp, 0) + 1
        if not cnt:
            continue
        best, n = max(cnt.items(), key=lambda kv: (kv[1], len(kv[0])))
        if n >= 2 or len(cnt) <= 3:
            g["titulo"] = best

    # junta unidades minúsculas e quebra as gigantes
    MIN_G, MAX_G = 5, 32
    merged: list[dict] = []
    for g in groups:
        if merged and len(merged[-1]["videos"]) < MIN_G and not (merged[-1]["explicit"] and g["explicit"] and merged[-1]["titulo"] != g["titulo"]) \
                and len(merged[-1]["videos"]) + len(g["videos"]) <= MAX_G:
            prev = merged[-1]
            if g["titulo"] and g["titulo"] != prev["titulo"]:
                joined = f"{prev['titulo']} · {g['titulo']}" if prev["titulo"] else g["titulo"]
                prev["titulo"] = joined if len(joined) <= 70 else prev["titulo"] or g["titulo"]
            prev["videos"].extend(g["videos"])
            prev["pdfs"].extend(g["pdfs"])
        else:
            merged.append(g)
    final: list[dict] = []
    for g in merged:
        n = len(g["videos"])
        if n > MAX_G:
            sizes = _chunk_sizes(n)
            start = 0
            for pi, sz in enumerate(sizes, 1):
                final.append({"titulo": f"{g['titulo']} — parte {pi}" if g["titulo"] else "", "videos": g["videos"][start:start + sz]})
                start += sz
        else:
            final.append({"titulo": g["titulo"], "videos": g["videos"]})

    # ---------- saída ----------
    out_items: list[dict] = []
    out_groups: list[dict] = []
    ordinal = 0
    for g in final:
        start = len(out_items)
        mats: set[int] = set()
        first_ord = ordinal + 1
        for v in g["videos"]:
            ordinal += 1
            row = {"msg_id": v["msg_id"], "tipo": "video", "titulo": v["titulo"], "duracao": v["duracao"],
                   "tamanho": v["tamanho"]}
            if v.get("num") is not None:
                row["num"] = v["num"]
            if v.get("nivel"):
                row["nivel"] = v["nivel"]
            ids = attached.get(v["msg_id"])
            if ids:
                row["pdf_ids"] = ids
                mats.update(ids)
            out_items.append(row)
        titulo = g["titulo"] or (f"Aulas {first_ord}–{ordinal}" if first_ord != ordinal else f"Aula {first_ord}")
        out_groups.append({"titulo": titulo, "inicio": start, "fim": len(out_items), "materiais": len(mats)})

    # PDFs sem aula: viram "Materiais do curso" (agrupados)
    loose = [p for p in pdfs if p["msg_id"] not in linked]
    if loose:
        only_pdf = not videos
        keys = [norm_search(p["titulo"]) for p in loose]
        sorted_ratio = sum(1 for a, b in zip(keys, keys[1:]) if a <= b) / max(1, len(keys) - 1)
        label = "Materiais" if only_pdf else "Materiais do curso"
        if only_pdf and sorted_ratio >= 0.9 and len(loose) > 40:
            buckets: dict[str, list[dict]] = {}
            for p, k in zip(loose, keys):
                buckets.setdefault((k[:1].upper() if k[:1].isalpha() else "#"), []).append(p)
            chunks = [(f"{letter}", lst) for letter, lst in buckets.items()]
        else:
            sizes = _chunk_sizes(len(loose), 30)
            chunks, s = [], 0
            for i, sz in enumerate(sizes, 1):
                chunks.append((f"{label}" if len(sizes) == 1 else f"{label} {s + 1}–{s + sz}", loose[s:s + sz]))
                s += sz
        for title, lst in chunks:
            start = len(out_items)
            for p in lst:
                out_items.append({"msg_id": p["msg_id"], "tipo": "pdf", "titulo": p["titulo"], "tag": p["tag"],
                                  "tamanho": p["tamanho"]})
            out_groups.append({"titulo": title, "inicio": start, "fim": len(out_items), "materiais": 0, "materiais_grupo": True})

    pdf_index = {p["msg_id"]: {"titulo": p["titulo"], "tag": p["tag"], "tamanho": p["tamanho"]} for p in pdfs}
    meta = course_meta_from_title(curso.get("titulo", ""))
    return {
        "id": cid,
        "titulo": nfc(curso.get("titulo", f"Curso {cid}")),
        **meta,
        "chat": chat_id,
        "itens": out_items,
        "grupos": out_groups,
        "pdf_index": pdf_index,
        "total_videos": len(videos),
        "total_pdfs": len(pdfs),
    }
