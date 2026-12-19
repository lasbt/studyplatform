(() => {
  "use strict";

  const APP = window.PLAYER_APP_NAME || "Sala de Estudos";
  const SAVE_INTERVAL_MS = 60_000;
  const LOCAL_SAVE_INTERVAL_MS = 15_000;
  const PROGRESS_KEY = "studyplatform_progress";
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
  const normalize = (value) => String(value || "")
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const plural = (count, singular, pluralForm) => `${count} ${count === 1 ? singular : pluralForm}`;
  const formatTime = (seconds) => {
    const value = Math.max(0, Math.floor(Number(seconds) || 0));
    const hours = Math.floor(value / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    return hours
      ? `${hours}:${String(minutes).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`
      : `${minutes}:${String(value % 60).padStart(2, "0")}`;
  };

  function readProgress() {
    try {
      const saved = JSON.parse(localStorage.getItem(PROGRESS_KEY) || "{}");
      return saved && typeof saved === "object" ? saved : {};
    } catch (error) {
      console.warn("O progresso local não pôde ser lido.", error);
      return {};
    }
  }

  const localProgress = readProgress();
  const state = {
    courses: [],
    course: null,
    current: null,
    byId: new Map(),
    byMessage: new Map(),
    pdfs: new Map(),
    done: new Set(Array.isArray(localProgress.concluidas) ? localProgress.concluidas : []),
    positions: { ...(localProgress.posicoes || {}) },
    lastLessons: { ...(localProgress.ultima_aula || {}) },
    watched: { ...(localProgress.assistido || {}) },
    videoLessons: [],
    showCatalog: false,
    courseQuery: "",
    lessonQuery: "",
    autoNext: localStorage.getItem("player_autonext") === "1",
    pending: new Map(),
    saveTimer: null,
    player: null,
    lastLocalSave: 0,
    lastServerSave: 0,
    lastPlaybackTime: 0,
  };

  async function getJson(url) {
    const response = await fetch(url);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.erro || `Falha ao carregar (${response.status}).`);
    return payload;
  }

  function persistProgress() {
    try {
      localStorage.setItem(PROGRESS_KEY, JSON.stringify({
        concluidas: [...state.done],
        posicoes: state.positions,
        ultima_aula: state.lastLessons,
        assistido: state.watched,
      }));
    } catch (error) {
      console.error("Não foi possível salvar o progresso neste dispositivo.", error);
      showVideoStatus("Não foi possível salvar localmente. Confira o espaço disponível.");
    }
  }

  function mergeServerProgress(progress) {
    if (!progress) return;
    state.done = new Set([...state.done, ...(progress.concluidas || [])]);
    state.positions = { ...(progress.posicoes || {}), ...state.positions };
    state.lastLessons = { ...(progress.ultima_aula || {}), ...state.lastLessons };
    for (const [id, seconds] of Object.entries(progress.assistido || {})) {
      state.watched[id] = Math.max(Number(seconds) || 0, Number(state.watched[id]) || 0);
    }
    persistProgress();
  }

  function showError(message) {
    $("appError").textContent = message;
    $("appError").hidden = false;
  }

  function showVideoStatus(message = "") {
    const status = $("videoStatus");
    if (!status) return;
    status.textContent = message;
    status.hidden = !message;
  }

  function renderCourses() {
    const query = normalize(state.courseQuery.trim());
    const videoCourses = state.courses.filter((course) => course.tipo === "video");
    const enrolled = videoCourses.filter((course) =>
      course.enrolled || state.lastLessons[course.id] || course.ultimo_item);
    const shown = state.showCatalog ? videoCourses : enrolled;
    const courses = shown.filter((course) =>
      !query || normalize(`${course.titulo} ${course.materia} ${course.professor}`).includes(query));

    $("catalogToggle").hidden = enrolled.length === videoCourses.length;
    $("catalogToggle").textContent = state.showCatalog ? "Mostrar meus cursos" : "Mostrar todos os cursos";
    $("libraryStatus").textContent = courses.length
      ? `${plural(courses.length, "curso", "cursos")}${state.showCatalog ? " no catálogo" : " iniciados"}`
      : query
        ? "Nenhum curso corresponde à busca."
        : state.showCatalog
          ? "Não há cursos disponíveis no catálogo."
          : "Você ainda não iniciou um curso.";
    $("courseList").innerHTML = courses.map((course) => {
      const savedId = state.lastLessons[course.id] || course.ultimo_item || "";
      const completed = Number(course.concluidas) || 0;
      const total = Number(course.total) || 0;
      const progress = total ? ` · ${completed}/${total} concluídas` : "";
      return `<a class="course-row" href="/courses/${encodeURIComponent(course.id)}">
        <span class="course-copy">
          <strong>${esc(course.titulo)}</strong>
          <span>${esc([course.materia, course.professor, course.ano].filter(Boolean).join(" · "))}${esc(progress)}</span>
        </span>
        <span class="course-continue">${savedId ? "Continuar →" : "Abrir →"}</span>
      </a>`;
    }).join("");
  }

  function setLibraryVisible() {
    if (state.current) queueSave(state.current, currentPosition());
    disposePlayer();
    state.course = null;
    state.current = null;
    $("courseLibrary").hidden = false;
    $("coursePage").hidden = true;
    $("backToCourses").hidden = true;
    document.title = `Videoaulas — ${APP}`;
    renderCourses();
  }

  function prepareCourse(course) {
    state.course = course;
    state.byId = new Map();
    state.byMessage = new Map();
    state.pdfs = new Map();
    for (const [messageId, pdf] of Object.entries(course.pdf_index || {})) {
      state.pdfs.set(Number(messageId), { ...pdf, msg_id: Number(messageId), tipo: "pdf" });
    }
    course.itens.forEach((item, index) => {
      item.id = `${course.id}:${item.msg_id}`;
      item.index = index;
      if (item.tipo !== "video") return;
      state.byId.set(item.id, item);
      state.byMessage.set(Number(item.msg_id), item);
    });
  }

  function disposePlayer() {
    if (state.player) {
      state.player.dispose();
      state.player = null;
    }
    $("videoMount").replaceChildren();
  }

  function currentPosition() {
    if (state.current && state.player && Number.isFinite(state.player.currentTime())) {
      return state.player.currentTime();
    }
    return 0;
  }

  function saveLocalPosition() {
    if (!state.current) return;
    const position = currentPosition();
    if (position > 0) state.positions[state.current.id] = position;
    persistProgress();
  }

  function queueSave(item, position = state.positions[item.id] || 0) {
    if (!state.course || !item) return;
    const payload = {
      id: item.id,
      curso_id: state.course.id,
      posicao: Number(Math.max(0, position).toFixed(1)),
      assistido: Number((Number(state.watched[item.id]) || 0).toFixed(1)),
    };
    state.positions[item.id] = payload.posicao;
    state.lastLessons[state.course.id] = item.id;
    state.pending.set(item.id, payload);
    persistProgress();
    if (!state.saveTimer) state.saveTimer = setTimeout(() => flushSaves(), SAVE_INTERVAL_MS);
  }

  async function flushSaves(useBeacon = false) {
    clearTimeout(state.saveTimer);
    state.saveTimer = null;
    const payloads = [...state.pending.values()];
    state.pending.clear();
    if (!payloads.length) return;

    if (useBeacon && navigator.sendBeacon) {
      for (const payload of payloads) {
        const sent = navigator.sendBeacon(
          "/api/posicao",
          new Blob([JSON.stringify(payload)], { type: "application/json" }),
        );
        if (!sent) state.pending.set(payload.id, payload);
      }
      if (state.pending.size && !state.saveTimer) {
        state.saveTimer = setTimeout(() => flushSaves(), SAVE_INTERVAL_MS);
      }
      return;
    }

    const failed = [];
    await Promise.all(payloads.map(async (payload) => {
      try {
        const response = await fetch("/api/posicao", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          keepalive: true,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
      } catch (error) {
        console.warn("Não foi possível sincronizar o progresso.", error);
        failed.push(payload);
      }
    }));
    for (const payload of failed) state.pending.set(payload.id, payload);
    if (failed.length) {
      showVideoStatus("Progresso salvo neste dispositivo; sincronização pendente.");
      if (!state.saveTimer) state.saveTimer = setTimeout(() => flushSaves(), SAVE_INTERVAL_MS);
    }
  }

  function saveCompletion(item) {
    if (state.done.has(item.id)) return;
    state.done.add(item.id);
    persistProgress();
    updateCourseProgress();
    renderLessonGroups();
    fetch("/api/concluir", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: item.id, concluida: true }),
    }).then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    }).catch((error) => console.warn("Conclusão salva localmente; sincronização pendente.", error));
  }

  function updateCourseProgress() {
    const lessons = [...state.byId.values()];
    const completed = lessons.filter((item) => state.done.has(item.id)).length;
    $("courseProgress").textContent = `${completed} de ${lessons.length} aulas concluídas`;
  }

  function renderLessonGroups() {
    if (!state.course) return;
    const query = normalize(state.lessonQuery.trim());
    const groups = state.course.grupos || [];
    $("lessonGroups").innerHTML = groups.map((group) => {
      const lessons = state.course.itens
        .slice(group.inicio, group.fim)
        .filter((item) => item.tipo === "video")
        .filter((item) => !query || normalize(`${item.titulo} ${group.titulo}`).includes(query));
      if (!lessons.length) return "";
      const expanded = Boolean(query || lessons.some((item) => item.id === state.current?.id));
      const rows = lessons.map((item) => `<li>
        <a class="lesson-link" href="/courses/${encodeURIComponent(state.course.id)}/${item.msg_id}"
          data-lesson-id="${esc(item.id)}" aria-current="${item.id === state.current?.id}">
          <span>${state.done.has(item.id) ? "✓" : formatTime(item.duracao)}</span>
          <span>${item.num ? `${item.num}. ` : ""}${esc(item.titulo)}</span>
        </a>
      </li>`).join("");
      return `<details class="lesson-group"${expanded ? " open" : ""}>
        <summary>${esc(group.titulo || "Videoaulas")} <span>(${lessons.length})</span></summary>
        <ul>${rows}</ul>
      </details>`;
    }).join("");
  }

  function renderRelatedPdfs(item) {
    const ids = item.pdf_ids || [];
    const pdfs = ids.map((id) => state.pdfs.get(Number(id))).filter(Boolean);
    $("materialsEmpty").hidden = pdfs.length > 0;
    $("pdfList").innerHTML = pdfs.map((pdf) => `<li class="pdf-row" data-pdf-row="${pdf.msg_id}">
      <span class="pdf-title">${esc(pdf.titulo)}</span>
      <button class="pdf-open" type="button" data-preview-pdf="${pdf.msg_id}">Visualizar aqui</button>
      <a href="/pdf/${pdf.msg_id}" target="_blank" rel="noopener">Abrir PDF</a>
      <a href="/pdf/${pdf.msg_id}?dl=1">Baixar</a>
    </li>`).join("");
    $("pdfPreview").replaceChildren();
  }

  function showPdfPreview(messageId) {
    const pdf = state.pdfs.get(Number(messageId));
    if (!pdf) return;
    const frame = document.createElement("iframe");
    frame.className = "pdf-frame";
    frame.src = `/pdf/${pdf.msg_id}#toolbar=1&navpanes=0`;
    frame.title = pdf.titulo;
    frame.loading = "lazy";
    $("pdfPreview").replaceChildren(frame);
    frame.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function selectLesson(item, { replace = false, play = false } = {}) {
    if (!item || item.tipo !== "video") return;
    if (state.current) {
      const oldPosition = currentPosition();
      if (oldPosition > 0) queueSave(state.current, oldPosition);
      disposePlayer();
    }
    state.current = item;
    state.lastLessons[state.course.id] = item.id;
    persistProgress();
    const path = `/courses/${encodeURIComponent(state.course.id)}/${item.msg_id}`;
    if (replace) history.replaceState(null, "", path);
    else history.pushState(null, "", path);
    renderCurrentLesson(play);
  }

  function renderCurrentLesson(play = false) {
    const item = state.current;
    if (!item || !state.course) return;
    const group = state.course.grupos.find((section) => item.index >= section.inicio && item.index < section.fim);
    $("courseLabel").textContent = [state.course.materia, state.course.professor].filter(Boolean).join(" · ");
    $("lessonTitle").textContent = `${item.num ? `${item.num}. ` : ""}${item.titulo}`;
    $("lessonSection").textContent = group?.titulo || "";
    $("sidebarCourseTitle").textContent = state.course.titulo;
    $("previousLesson").disabled = item.indexInVideos <= 0;
    $("nextLesson").disabled = item.indexInVideos >= state.videoLessons.length - 1;
    $("autoNext").checked = state.autoNext;

    const channelId = String(state.course.chat || "").replace(/^-100/, "").replace(/^-/, "");
    const telegramLink = /^\d+$/.test(channelId) ? `https://t.me/c/${channelId}/${item.msg_id}` : "";
    $("openTelegram").hidden = !telegramLink;
    if (telegramLink) $("openTelegram").href = telegramLink;
    renderRelatedPdfs(item);
    renderLessonGroups();
    updateCourseProgress();
    showVideoStatus("");
    const video = document.createElement("video");
    video.id = "videoPlayer";
    video.className = "video-js vjs-big-play-centered";
    video.controls = true;
    video.preload = "metadata";
    video.playsInline = true;
    $("videoMount").replaceChildren(video);
    if (!window.videojs) {
      showVideoStatus("O player não carregou. Atualize a página e tente novamente.");
      return;
    }
    const player = window.videojs(video, {
      controls: true,
      fluid: false,
      language: "pt-BR",
      playbackRates: [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2],
      controlBar: {
        children: [
          "playToggle", "volumePanel", "currentTimeDisplay", "timeDivider",
          "durationDisplay", "progressControl", "playbackRateMenuButton",
          "pictureInPictureToggle", "fullscreenToggle",
        ],
      },
    });
    state.player = player;
    state.lastLocalSave = Date.now();
    state.lastServerSave = Date.now();
    state.lastPlaybackTime = 0;
    const videoPosition = Number(state.positions[item.id]) || 0;

    player.on("loadedmetadata", () => {
      if (videoPosition > 3 && videoPosition < player.duration() - 5) {
        player.currentTime(videoPosition);
        showVideoStatus(`Retomando de ${formatTime(videoPosition)}.`);
        setTimeout(() => showVideoStatus(""), 2500);
      }
      state.lastPlaybackTime = player.currentTime();
    });
    player.on("seeking", () => { state.lastPlaybackTime = player.currentTime(); });
    player.on("seeked", () => { state.lastPlaybackTime = player.currentTime(); });
    player.on("timeupdate", () => {
      const position = player.currentTime();
      const now = Date.now();
      const delta = position - state.lastPlaybackTime;
      state.lastPlaybackTime = position;
      if (!player.paused() && !player.seeking() && delta > 0 && delta <= 2) {
        state.watched[item.id] = Math.min(
          Number(item.duracao) || Infinity,
          (Number(state.watched[item.id]) || 0) + delta,
        );
      }
      if (now - state.lastLocalSave >= LOCAL_SAVE_INTERVAL_MS) {
        state.lastLocalSave = now;
        state.positions[item.id] = position;
        persistProgress();
      }
      if (now - state.lastServerSave >= SAVE_INTERVAL_MS) {
        state.lastServerSave = now;
        queueSave(item, position);
      }
    });
    player.on("pause", () => {
      const position = player.currentTime();
      state.positions[item.id] = position;
      queueSave(item, position);
    });
    player.on("ended", () => {
      const position = player.currentTime();
      state.positions[item.id] = position;
      queueSave(item, position);
      if (player.duration() > 0 && Number(state.watched[item.id]) >= player.duration() * 0.9) {
        saveCompletion(item);
      }
      if (state.autoNext) {
        const next = state.videoLessons[item.indexInVideos + 1];
        if (next) selectLesson(next, { play: true });
      }
    });
    player.on("error", () => showVideoStatus("Não foi possível carregar o vídeo. Verifique a conexão e tente novamente."));
    player.src({ src: `/stream/${item.msg_id}`, type: item.mime || "video/mp4" });
    if (play) player.play().catch(() => {});
  }

  async function openCourse(courseId, messageId) {
    if (state.current) {
      queueSave(state.current, currentPosition());
      state.current = null;
    }
    disposePlayer();
    $("courseLibrary").hidden = true;
    $("coursePage").hidden = false;
    $("backToCourses").hidden = false;
    $("lessonTitle").textContent = "Carregando aula…";
    try {
      const course = await getJson(`/api/curso/${encodeURIComponent(courseId)}`);
      prepareCourse(course);
      state.videoLessons = [...state.byId.values()];
      state.videoLessons.forEach((item, index) => { item.indexInVideos = index; });
      const summary = state.courses.find((item) => item.id === course.id);
      const lastId = state.lastLessons[course.id] || summary?.ultimo_item || "";
      const savedMessageId = typeof lastId === "string" ? Number(lastId.split(":").pop()) : 0;
      const selected = (messageId && state.byMessage.get(messageId))
        || state.byMessage.get(savedMessageId)
        || state.videoLessons[0];
      if (!selected) {
        $("lessonTitle").textContent = "Este curso não tem videoaulas.";
        $("lessonSection").textContent = "";
        $("pdfList").replaceChildren();
        $("materialsEmpty").hidden = false;
        return;
      }
      selectLesson(selected, { replace: true });
      document.title = `${selected.titulo} — ${APP}`;
    } catch (error) {
      showError(`Não foi possível abrir o curso: ${error.message}`);
    }
  }

  async function route() {
    $("appError").hidden = true;
    const match = location.pathname.match(/^\/courses\/([^/]+)(?:\/(\d+))?\/?$/);
    if (!match) {
      setLibraryVisible();
      return;
    }
    let courseId;
    try {
      courseId = decodeURIComponent(match[1]);
    } catch {
      showError("Endereço de curso inválido.");
      return;
    }
    const messageId = match[2] ? Number(match[2]) : null;
    if (state.course?.id === courseId && messageId) {
      const lesson = state.byMessage.get(messageId);
      if (lesson) selectLesson(lesson, { replace: true });
      return;
    }
    await openCourse(courseId, messageId);
  }

  function navigateLink(event) {
    const link = event.target.closest("a[href]");
    if (!link || link.dataset.lessonId || link.target || link.origin !== location.origin) return;
    if (!/^\/(?:courses)(?:\/|$)/.test(link.pathname)) return;
    event.preventDefault();
    if (link.pathname === location.pathname) return;
    history.pushState(null, "", link.href);
    route();
  }

  $("courseSearch").addEventListener("input", (event) => {
    state.courseQuery = event.target.value;
    renderCourses();
  });
  $("catalogToggle").addEventListener("click", () => {
    state.showCatalog = !state.showCatalog;
    renderCourses();
  });
  $("lessonSearch").addEventListener("input", (event) => {
    state.lessonQuery = event.target.value;
    renderLessonGroups();
  });
  $("lessonGroups").addEventListener("click", (event) => {
    const link = event.target.closest("[data-lesson-id]");
    if (!link) return;
    event.preventDefault();
    const item = state.byId.get(link.dataset.lessonId);
    if (item) selectLesson(item);
  });
  $("pdfList").addEventListener("click", (event) => {
    const button = event.target.closest("[data-preview-pdf]");
    if (button) showPdfPreview(button.dataset.previewPdf);
  });
  $("previousLesson").addEventListener("click", () => {
    const previous = state.videoLessons[state.current?.indexInVideos - 1];
    if (previous) selectLesson(previous);
  });
  $("nextLesson").addEventListener("click", () => {
    const next = state.videoLessons[state.current?.indexInVideos + 1];
    if (next) selectLesson(next);
  });
  $("autoNext").addEventListener("change", (event) => {
    state.autoNext = event.target.checked;
    localStorage.setItem("player_autonext", state.autoNext ? "1" : "0");
  });
  document.addEventListener("click", navigateLink);
  window.addEventListener("popstate", route);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      saveLocalPosition();
      if (state.current) queueSave(state.current, currentPosition());
      flushSaves(true);
    }
  });
  window.addEventListener("pagehide", () => {
    saveLocalPosition();
    if (state.current) queueSave(state.current, currentPosition());
    flushSaves(true);
  });
  window.addEventListener("keydown", (event) => {
    if (!state.player || event.ctrlKey || event.metaKey || event.altKey) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName) || event.target.closest(".video-js")) return;
    const player = state.player;
    if (event.code === "Space") {
      event.preventDefault();
      player.paused() ? player.play().catch(() => {}) : player.pause();
    } else if (event.key === "ArrowLeft") {
      player.currentTime(Math.max(0, player.currentTime() - 5));
    } else if (event.key === "ArrowRight") {
      player.currentTime(Math.min(player.duration() || 0, player.currentTime() + 5));
    }
  });

  async function init() {
    try {
      const data = await getJson("/api/cursos");
      state.courses = data.cursos || [];
      mergeServerProgress(data.progresso);
      $("courseLibrary").hidden = false;
      renderCourses();
      await route();
    } catch (error) {
      $("courseLibrary").hidden = false;
      $("libraryStatus").textContent = "Não foi possível carregar o catálogo.";
      showError(error.message);
    }
  }

  init();
})();
