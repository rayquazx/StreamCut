// Logs what a preview <video> actually got, so "black picture, audio plays" can be told apart:
// 0x0 frame = codec the browser cannot decode; error code = load/decode failure;
// normal size + no error = the picture is lost later (GPU / compositing). Problems are logged
// as warnings, which main writes to main.log.

const PROBES = ['video/mp4; codecs="avc1.42E01E, mp4a.40.2"', 'video/mp4; codecs="hvc1.1.6.L93.B0"', 'video/mp4; codecs="av01.0.05M.08"']

/** Short codec support summary, e.g. "avc1=probably hvc1= av01=probably". */
export function codecSupport(video: Pick<HTMLVideoElement, 'canPlayType'>): string {
  return PROBES.map((p) => `${/codecs="(\w+)/.exec(p)?.[1]}=${video.canPlayType(p)}`).join(' ')
}

/** Attaches diagnostic listeners; returns the cleanup. */
export function watchVideo(video: HTMLVideoElement, label: string): () => void {
  const tag = `[video:${label}]`
  const onMeta = () => {
    const size = `${video.videoWidth}x${video.videoHeight}`
    if (video.videoWidth === 0 || video.videoHeight === 0) {
      console.warn(`${tag} no video frames (${size}) — codec not decodable? ${codecSupport(video)} src=${video.currentSrc}`)
    } else {
      console.info(`${tag} loadedmetadata ${size}, ${video.duration.toFixed(2)} s`)
    }
  }
  const onError = () => {
    const err = video.error
    console.warn(`${tag} error code=${err?.code ?? '?'} ${err?.message ?? ''} ${codecSupport(video)} src=${video.currentSrc}`)
  }
  const onCanPlay = () => console.info(`${tag} canplay readyState=${video.readyState}`)
  video.addEventListener('loadedmetadata', onMeta)
  video.addEventListener('error', onError)
  video.addEventListener('canplay', onCanPlay, { once: true })
  return () => {
    video.removeEventListener('loadedmetadata', onMeta)
    video.removeEventListener('error', onError)
    video.removeEventListener('canplay', onCanPlay)
  }
}
