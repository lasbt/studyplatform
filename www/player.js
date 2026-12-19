import Plyr from "/static/vendor/plyr/plyr.min.mjs";

const controls = [
  "play-large", "play", "progress", "current-time", "duration",
  "mute", "volume", "settings", "pip", "fullscreen",
];

export function createVideoPlayer(mount, item) {
  const video = document.createElement("video");
  video.className = "plyr-video";
  video.controls = true;
  video.preload = "metadata";
  video.playsInline = true;
  video.src = `/stream/${item.msg_id}`;
  mount.replaceChildren(video);
  const player = new Plyr(video, {
    controls,
    settings: ["speed"],
    speed: { selected: 1, options: [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2] },
    keyboard: { focused: true, global: false },
    tooltips: { controls: true, seek: true },
    i18n: {
      play: "Reproduzir", pause: "Pausar", mute: "Silenciar", unmute: "Ativar som",
      settings: "Configurações", speed: "Velocidade", normal: "Normal",
      currentTime: "Tempo atual", duration: "Duração", enterFullscreen: "Tela cheia",
      exitFullscreen: "Sair da tela cheia", enterPIP: "Picture-in-picture",
      exitPIP: "Sair do picture-in-picture", rewind: "Voltar {seektime} segundos",
      fastForward: "Avançar {seektime} segundos", seek: "Buscar",
      seekLabel: "{currentTime} de {duration}", playbackRate: "Velocidade",
      played: "Reproduzido", buffered: "Carregado", volume: "Volume",
    },
  });
  return { player, video };
}

export function formatTime(seconds) {
  const value = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`
    : `${minutes}:${String(value % 60).padStart(2, "0")}`;
}
