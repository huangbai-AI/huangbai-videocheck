const playlist = "stream/index.m3u8";
if (video.canPlayType("application/vnd.apple.mpegurl")) {
  video.src = playlist;
} else if (window.Hls && Hls.isSupported()) {
  const stream = new Hls({ maxBufferLength: 20, backBufferLength: 10 });
  stream.loadSource(playlist);
  stream.attachMedia(video);
  stream.on(Hls.Events.ERROR, (_, error) => {
    if (error.fatal) $("video-error").hidden = false;
  });
  window.addEventListener("pagehide", () => stream.destroy(), { once: true });
} else {
  $("video-error").hidden = false;
}
