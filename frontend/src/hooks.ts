import { RefObject, useEffect, useRef, useState } from "react";
import { api, isActive, Job } from "./api";
import { edgeFade, gainAt, Point } from "./music";

/** Polls a job while it is in a running state; stops by itself once it settles. */
export function useJob(initial: Job | null) {
  const [job, setJob] = useState<Job | null>(initial);
  const running = job && isActive(job);

  useEffect(() => {
    if (!job || !running) return;
    const timer = setInterval(() => api.getJob(job.id).then(setJob).catch(() => undefined), 1000);
    return () => clearInterval(timer);
  }, [job?.id, running]);

  return [job, setJob] as const;
}

interface PreviewOptions {
  enabled: boolean;
  url: string | null; // the uploaded music
  points: Point[]; // volume envelope on the highlight's timeline
  base: number; // overall music volume
  duration: number; // highlight length
  gainDb: number; // loudness correction the server mix applies
}

const MAX_DRIFT = 0.15; // seconds the music may drift from the video before it is re-synced

/**
 * Live music preview: plays the music in step with ``video`` (looping, like the server mix) through
 * Web Audio, with the volume envelope applied as the video plays. Nothing is rendered on the server.
 */
export function useMusicPreview(video: RefObject<HTMLVideoElement>, opts: PreviewOptions) {
  const live = useRef(opts);
  live.current = opts;

  useEffect(() => {
    const v = video.current;
    if (!opts.enabled || !opts.url || !v) return;
    const audio = new Audio(opts.url);
    audio.loop = true;
    audio.preload = "auto";
    let ctx: AudioContext | null = null;
    let gain: GainNode | null = null;
    let frame = 0;

    const graph = () => {
      if (ctx) return;
      ctx = new AudioContext();
      gain = ctx.createGain();
      gain.gain.value = 0;
      ctx.createMediaElementSource(audio).connect(gain).connect(ctx.destination);
    };
    const target = () => {
      const len = audio.duration;
      return Number.isFinite(len) && len > 0 ? v.currentTime % len : v.currentTime;
    };
    const sync = (force = false) => {
      const len = audio.duration;
      if (!Number.isFinite(len) || len <= 0) return;
      const want = target();
      const diff = Math.abs(audio.currentTime - want);
      if (force || Math.min(diff, len - diff) > MAX_DRIFT) audio.currentTime = want;
    };
    const level = () => {
      const o = live.current;
      const t = v.currentTime;
      const g = gainAt(o.points, o.base, t) * edgeFade(t, o.duration) * Math.min(4, 10 ** (o.gainDb / 20));
      if (ctx && gain) gain.gain.setTargetAtTime(g, ctx.currentTime, 0.015);
    };
    const tick = () => {
      level();
      if (!v.paused) sync();
      frame = requestAnimationFrame(tick);
    };
    const onPlay = () => {
      graph();
      void ctx!.resume();
      level();
      sync(true);
      audio.playbackRate = v.playbackRate;
      audio.play().catch(() => undefined);
    };
    const onPause = () => audio.pause();
    const onSeeked = () => sync(true);
    const onRate = () => { audio.playbackRate = v.playbackRate; };
    const onMeta = () => sync(true);

    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    v.addEventListener("ended", onPause);
    v.addEventListener("seeked", onSeeked);
    v.addEventListener("ratechange", onRate);
    audio.addEventListener("loadedmetadata", onMeta);
    frame = requestAnimationFrame(tick);
    if (!v.paused) onPlay(); // turned on while the video is already playing

    return () => {
      cancelAnimationFrame(frame);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
      v.removeEventListener("ended", onPause);
      v.removeEventListener("seeked", onSeeked);
      v.removeEventListener("ratechange", onRate);
      audio.removeEventListener("loadedmetadata", onMeta);
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
      void (ctx as AudioContext | null)?.close();
    };
  }, [opts.enabled, opts.url, video]);
}
