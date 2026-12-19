import { createVideoPlayer, formatTime } from "./player.js";

const APP = "Videoaulas";
const SAVE_INTERVAL = 60_000;
const STORAGE_KEY = "studyplatform_progress";
const SEARCH_PAGE_SIZE = 100;
const $ = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]));
const normalize = (value) => String(value || "").normalize("NFKD")
  .replace(/[\u0300-\u036f]/g, "").toLowerCase();
const asObject = (value) => value && typeof value === "object" && !Array.isArray(value) ? value : {};

function readLocal() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    return asObject(saved);
  } catch (error) {
    console.warn("O progresso local não pôde ser lido.", error);
    return {};
  }
}

function readAutoNext() {
  try {
    return localStorage.getItem("player_autonext") === "1";
  } catch (error) {
    console.warn("A preferência de reprodução não pôde ser lida.", error);
    return false;
  }
}

function legacyMigrationDone() {
  try {
    return localStorage.getItem("studyplatform_legacy_migrated") === "1";
  } catch (error) {
    console.warn("O estado da migração local não pôde ser lido.", error);
    return false;
  }
}

function markLegacyMigrationDone() {
  try {
    localStorage.setItem("studyplatform_legacy_migrated", "1");
  } catch (error) {
    console.warn("O estado da migração local não pôde ser salvo.", error);
  }
}

const local = readLocal();
const state = {
  courses: [], course: null, current: null, byId: new Map(), byMessage: new Map(),
  lessons: [], done: new Set(Array.isArray(local.concluidas) ? local.concluidas.map(String) : []),
  positions: { ...asObject(local.posicoes) },
  lastLessons: { ...asObject(local.ultima_aula) },
  lastLessonInfo: { ...asObject(local.ultima_aula_detalhes) },
  watched: { ...asObject(local.assistido) },
  migrationDone: legacyMigrationDone(),
  player: null, video: null, expandedGroups: new Set(), searchLimit: SEARCH_PAGE_SIZE,
  catalogAvailable: true, showCatalog: false, courseQuery: "", lessonQuery: "", autoNext: readAutoNext(),
  lastSave: 0, lastPlaybackTime: 0,
};

async function getJson(url) {
  const response = await fetch(url);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.erro || `Falha ao carregar (${response.status}).`);
  return payload;
}

function reportError(message) {
  $("appError").textContent = message;
  $("appError").hidden = false;
}

function showVideoStatus(message = "") {
  $("videoStatus").textContent = message;
  $("videoStatus").hidden = !message;
}

function persistLocal() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      concluidas: [...state.done], posicoes: state.positions,
      ultima_aula: state.lastLessons, ultima_aula_detalhes: state.lastLessonInfo,
      assistido: state.watched,
    }));
  } catch (error) {
    console.error("Não foi possível salvar o progresso neste dispositivo.", error);
    showVideoStatus("Não foi possível salvar localmente. Confira o espaço disponível.");
  }
}

function mergeLegacyProgress(progress) {
  if (!progress) return;
  state.done = new Set([...state.done, ...(progress.concluidas || []).map(String)]);
  state.positions = { ...(progress.posicoes || {}), ...state.positions };
  state.lastLessons = { ...(progress.ultima_aula || {}), ...state.lastLessons };
  for (const [id, seconds] of Object.entries(progress.assistido || {})) {
    state.watched[id] = Math.max(Number(seconds) || 0, Number(state.watched[id]) || 0);
  }
  persistLocal();
}

function saveProgress(item, position = 0, completed = false) {
  if (!state.course || !item) return;
  const duration = Number(item.duracao) || Number(state.video?.duration) || 0;
  const savedPosition = Math.max(0, Number(position) || 0);
  if (completed) state.done.add(item.id);
  state.positions[item.id] = savedPosition;
  state.lastLessons[state.course.id] = item.id;
  state.lastLessonInfo[state.course.id] = {
    id: item.id, msg_id: item.msg_id, titulo: item.titulo, duracao: duration,
    posicao: savedPosition, restante_segundos: Math.max(0, duration - savedPosition),
  };
  persistLocal();
}

function renderCourses() {
  const available = state.courses.filter((course) => course.total > 0);
  const started = available.filter((course) => course.enrolled || state.lastLessons[course.id]);
  const base = state.showCatalog ? available : started;
  const query = normalize(state.courseQuery.trim());
  const courses = base.filter((course) =>
    !query || normalize(`${course.titulo} ${course.materia} ${course.professor}`).includes(query));
  $("catalogToggle").hidden = started.length === available.length;
  $("catalogToggle").textContent = state.showCatalog ? "Mostrar meus cursos" : "Ver todos os cursos";
  $("libraryStatus").textContent = !state.catalogAvailable
    ? "Catálogo ausente; o servidor iniciou sem arquivos JSON."
    : courses.length
    ? `${courses.length} ${courses.length === 1 ? "curso" : "cursos"}${state.showCatalog ? " no catálogo" : " em andamento"}`
    : query ? "Nenhum curso corresponde à busca."
      : state.showCatalog ? "Nenhum curso com videoaulas disponível." : "Você ainda não iniciou um curso.";
  $("courseList").innerHTML = courses.map((course) => {
    const lastId = String(state.lastLessons[course.id] || "");
    const last = state.lastLessonInfo[course.id]?.id === lastId ? state.lastLessonInfo[course.id] : null;
    const prefix = `${course.id}:`;
    const completed = [...state.done].filter((id) => id.startsWith(prefix)).length;
    const resume = last
      ? `${last.titulo} · faltam ${formatTime(last.restante_segundos)}`
      : lastId ? "Continuar da última aula" : "Começar curso";
    return `<a class="course-row" href="/courses/${encodeURIComponent(course.id)}">
      <span class="course-mark" aria-hidden="true">▶</span>
      <span class="course-copy">
        <strong>${escapeHtml(course.titulo)}</strong>
        <span>${escapeHtml([course.materia, course.professor, course.ano].filter(Boolean).join(" · "))}</span>
        <span class="course-resume">${escapeHtml(resume)}</span>
        <span>${completed}/${course.total} aulas concluídas</span>
      </span>
      <span class="course-continue">${lastId ? "Retomar →" : "Abrir →"}</span>
    </a>`;
  }).join("");
}

function currentPosition() {
  return state.player && Number.isFinite(state.player.currentTime) ? state.player.currentTime : 0;
}

function disposePlayer() {
  if (state.player) state.player.destroy();
  state.player = state.video = null;
  $("videoMount").replaceChildren();
}

function saveCurrentPosition() {
  if (state.current) saveProgress(state.current, currentPosition());
}

function setLibraryVisible() {
  saveCurrentPosition();
  disposePlayer();
  state.course = state.current = null;
  $("courseLibrary").hidden = false;
  $("coursePage").hidden = true;
  $("backToCourses").hidden = true;
  document.title = APP;
  renderCourses();
}

function prepareCourse(course) {
  state.course = course;
  state.byId.clear();
  state.byMessage.clear();
  course.itens.forEach((item, index) => {
    item.index = item.indexInVideos = index;
    state.byId.set(item.id, item);
    state.byMessage.set(Number(item.msg_id), item);
  });
  state.lessons = course.itens;
  state.expandedGroups.clear();
}

function renderLessonGroups() {
  if (!state.course) return;
  const query = normalize(state.lessonQuery.trim());
  const matches = query ? state.lessons.filter((item) =>
    normalize(item.titulo).includes(query)) : [];
  const shown = matches.slice(0, state.searchLimit);
  if (query && !matches.length) {
    $("lessonGroups").innerHTML = '<p class="status">Nenhuma aula corresponde à busca.</p>';
    return;
  }
  $("lessonGroups").innerHTML = state.course.grupos.map((group, index) => {
    const open = Boolean(query || state.expandedGroups.has(index));
    const items = query
      ? shown.filter((item) => item.index >= group.inicio && item.index < group.fim)
      : open ? state.lessons.slice(group.inicio, group.fim) : [];
    const rows = items.map((item) => `<li>
      <a class="lesson-link" href="/courses/${encodeURIComponent(state.course.id)}/${item.msg_id}"
        data-lesson-id="${escapeHtml(item.id)}" aria-current="${item.id === state.current?.id}">
        <span>${state.done.has(item.id) ? "✓" : formatTime(item.duracao)}</span>
        <span>${item.num ? `${item.num}. ` : ""}${escapeHtml(item.titulo)}</span>
      </a>
    </li>`).join("");
    return `<details data-group="${index}"${open ? " open" : ""}>
      <summary>${escapeHtml(group.titulo)}</summary>${items.length ? `<ul>${rows}</ul>` : ""}
    </details>`;
  }).join("");
  if (query && matches.length > shown.length) {
    $("lessonGroups").insertAdjacentHTML("beforeend",
      `<button class="text-button" type="button" data-more-lessons>Mostrar mais aulas (${matches.length - shown.length})</button>`);
  }
}

function updateCourseProgress() {
  const completed = state.lessons.filter((item) => state.done.has(item.id)).length;
  $("courseProgress").textContent = `${completed} de ${state.lessons.length} aulas concluídas`;
}

function updateRemaining(position = currentPosition()) {
  if (!state.current) return;
  const duration = Number(state.video?.duration) || Number(state.current.duracao) || 0;
  $("remainingTime").textContent = duration
    ? `Faltam ${formatTime(Math.max(0, duration - position))} nesta aula`
    : "O tempo restante será exibido quando o vídeo carregar.";
}

function telegramMessageUrl(chatId, messageId) {
  const rawId = String(chatId || "");
  const channelId = rawId.startsWith("-100") ? rawId.slice(4) : /^\d+$/.test(rawId) ? rawId : "";
  return /^\d+$/.test(channelId) ? `https://t.me/c/${channelId}/${messageId}` : "";
}

function renderDocuments(item) {
  const documents = (item.apostilas || []).map((document) => ({
    ...document, url: telegramMessageUrl(state.course.chat, document.msg_id),
  })).filter((document) => document.url);
  $("documentsSection").hidden = documents.length === 0;
  $("documentsList").innerHTML = documents.map((document) => `<li>
    <a href="${escapeHtml(document.url)}" target="_blank" rel="noopener noreferrer">
      ${escapeHtml(document.titulo)} <span>Abrir mensagem no Telegram ↗</span>
    </a>
  </li>`).join("");
}

function selectLesson(item, { replace = false, play = false } = {}) {
  if (!item) return;
  saveCurrentPosition();
  disposePlayer();
  state.current = item;
  state.lastLessons[state.course.id] = item.id;
  state.lastLessonInfo[state.course.id] = {
    id: item.id, msg_id: item.msg_id, titulo: item.titulo, duracao: item.duracao,
    posicao: Number(state.positions[item.id]) || 0,
    restante_segundos: Math.max(0, item.duracao - (Number(state.positions[item.id]) || 0)),
  };
  const groupIndex = state.course.grupos.findIndex((group) =>
    item.index >= group.inicio && item.index < group.fim);
  state.expandedGroups.clear();
  if (groupIndex >= 0) state.expandedGroups.add(groupIndex);
  persistLocal();
  history[replace ? "replaceState" : "pushState"](
    null, "", `/courses/${encodeURIComponent(state.course.id)}/${item.msg_id}`,
  );
  renderCurrentLesson(play);
}

function renderCurrentLesson(play = false) {
  const item = state.current;
  const course = state.course;
  const group = course.grupos.find((section) => item.index >= section.inicio && item.index < section.fim);
  $("courseLabel").textContent = [course.materia, course.professor].filter(Boolean).join(" · ");
  $("lessonTitle").textContent = `${item.num ? `${item.num}. ` : ""}${item.titulo}`;
  $("lessonSection").textContent = group?.titulo || "";
  $("sidebarCourseTitle").textContent = course.titulo;
  $("previousLesson").disabled = item.indexInVideos === 0;
  $("nextLesson").disabled = item.indexInVideos === state.lessons.length - 1;
  $("autoNext").checked = state.autoNext;
  $("remainingTime").textContent = "";
  const telegramUrl = telegramMessageUrl(course.chat, item.msg_id);
  $("openTelegram").hidden = !telegramUrl;
  if (telegramUrl) $("openTelegram").href = telegramUrl;
  renderDocuments(item);
  renderLessonGroups();
  updateCourseProgress();
  showVideoStatus("");

  const { player, video } = createVideoPlayer($("videoMount"), item);
  state.player = player;
  state.video = video;
  state.lastSave = Date.now();
  state.lastPlaybackTime = 0;
  const resumePosition = Number(state.positions[item.id]) || 0;
  video.addEventListener("loadedmetadata", () => {
    if (resumePosition > 3 && resumePosition < video.duration - 5) {
      player.currentTime = resumePosition;
      showVideoStatus(`Retomando de ${formatTime(resumePosition)}.`);
      setTimeout(() => showVideoStatus(""), 2500);
    }
    state.lastPlaybackTime = video.currentTime;
    updateRemaining(video.currentTime);
  });
  video.addEventListener("seeking", () => { state.lastPlaybackTime = video.currentTime; });
  video.addEventListener("seeked", () => { state.lastPlaybackTime = video.currentTime; });
  video.addEventListener("timeupdate", () => {
    const now = Date.now();
    const position = video.currentTime;
    const delta = position - state.lastPlaybackTime;
    state.lastPlaybackTime = position;
    if (!video.paused && !video.seeking && delta > 0 && delta <= 2) {
      state.watched[item.id] = Math.min(
        Number(item.duracao) || Infinity, (Number(state.watched[item.id]) || 0) + delta,
      );
    }
    updateRemaining(position);
    if (now - state.lastSave >= SAVE_INTERVAL) {
      state.lastSave = now;
      saveProgress(item, position);
    }
  });
  video.addEventListener("pause", () => saveProgress(item, video.currentTime));
  video.addEventListener("ended", () => {
    const watched = Number(state.watched[item.id]) || 0;
    const completed = video.duration > 0 && watched >= video.duration * 0.9;
    saveProgress(item, video.currentTime, completed);
    if (completed) {
      updateCourseProgress();
      renderLessonGroups();
    }
    if (state.autoNext && state.lessons[item.indexInVideos + 1]) {
      selectLesson(state.lessons[item.indexInVideos + 1], { play: true });
    }
  });
  video.addEventListener("error", () => showVideoStatus("Não foi possível carregar o vídeo. Verifique a conexão."));
  if (play) player.play().catch(() => {});
}

async function openCourse(courseId, messageId) {
  saveCurrentPosition();
  disposePlayer();
  state.course = state.current = null;
  $("courseLibrary").hidden = true;
  $("coursePage").hidden = false;
  $("backToCourses").hidden = false;
  $("lessonTitle").textContent = "Carregando curso…";
  $("documentsSection").hidden = true;
  $("documentsList").replaceChildren();
  $("lessonGroups").replaceChildren();
  try {
    const course = await getJson(`/api/curso/${encodeURIComponent(courseId)}`);
    prepareCourse(course);
    $("sidebarCourseTitle").textContent = course.titulo;
    updateCourseProgress();
    const lastId = String(state.lastLessons[course.id] || "");
    const savedMessage = Number(lastId.split(":").pop());
    const requested = messageId ? state.byMessage.get(messageId) : null;
    if (messageId && !requested) {
      $("lessonTitle").textContent = "Aula não encontrada neste curso.";
      $("lessonSection").textContent = "";
      return;
    }
    const selected = requested || state.byMessage.get(savedMessage) || state.lessons[0];
    if (!selected) {
      $("lessonTitle").textContent = "Este curso ainda não tem videoaulas.";
      $("lessonSection").textContent = "";
      return;
    }
    selectLesson(selected, { replace: true });
    document.title = `${selected.titulo} — ${APP}`;
  } catch (error) {
    reportError(`Não foi possível abrir o curso: ${error.message}`);
  }
}

async function route() {
  $("appError").hidden = true;
  const match = location.pathname.match(/^\/courses\/([^/]+)(?:\/(\d+))?\/?$/);
  if (!match) return setLibraryVisible();
  let courseId;
  try {
    courseId = decodeURIComponent(match[1]);
  } catch {
    reportError("Endereço de curso inválido.");
    return;
  }
  const messageId = match[2] ? Number(match[2]) : null;
  if (state.course?.id === courseId && messageId) {
    const item = state.byMessage.get(messageId);
    if (item) selectLesson(item, { replace: true });
    return;
  }
  await openCourse(courseId, messageId);
}

function navigate(event) {
  const link = event.target.closest("a[href]");
  if (!link || link.target || link.origin !== location.origin || !/^\/courses(?:\/|$)/.test(link.pathname)) return;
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
  state.searchLimit = SEARCH_PAGE_SIZE;
  renderLessonGroups();
});
$("lessonGroups").addEventListener("click", (event) => {
  const more = event.target.closest("[data-more-lessons]");
  if (more) {
    state.searchLimit += SEARCH_PAGE_SIZE;
    renderLessonGroups();
    return;
  }
  const link = event.target.closest("[data-lesson-id]");
  if (!link) return;
  event.preventDefault();
  const item = state.byId.get(link.dataset.lessonId);
  if (item) selectLesson(item);
});
$("lessonGroups").addEventListener("toggle", (event) => {
  const details = event.target;
  if (!details.matches("details[data-group]")) return;
  const index = Number(details.dataset.group);
  if (details.open) state.expandedGroups.add(index);
  else state.expandedGroups.delete(index);
  renderLessonGroups();
}, true);
$("previousLesson").addEventListener("click", () => {
  const item = state.lessons[state.current?.indexInVideos - 1];
  if (item) selectLesson(item);
});
$("nextLesson").addEventListener("click", () => {
  const item = state.lessons[state.current?.indexInVideos + 1];
  if (item) selectLesson(item);
});
$("autoNext").addEventListener("change", (event) => {
  state.autoNext = event.target.checked;
  try {
    localStorage.setItem("player_autonext", state.autoNext ? "1" : "0");
  } catch (error) {
    console.warn("A preferência de reprodução não pôde ser salva.", error);
  }
});
document.addEventListener("click", navigate);
window.addEventListener("popstate", route);
window.addEventListener("pagehide", saveCurrentPosition);

async function init() {
  try {
    const data = await getJson(`/api/cursos${state.migrationDone ? "" : "?legacy=1"}`);
    if (!state.migrationDone) {
      mergeLegacyProgress(data.progresso);
      state.migrationDone = true;
      markLegacyMigrationDone();
    }
    state.courses = data.cursos || [];
    state.catalogAvailable = data.catalogo_disponivel !== false;
    $("courseLibrary").hidden = false;
    renderCourses();
    await route();
  } catch (error) {
    $("courseLibrary").hidden = false;
    $("libraryStatus").textContent = "Não foi possível carregar os cursos.";
    reportError(error.message);
  }
}

init();
