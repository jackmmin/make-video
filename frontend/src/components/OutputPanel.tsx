import { useEffect, useMemo, useRef, useState } from "react";
import { api, Job, Waveform } from "../api";
import { useMusicPreview } from "../hooks";
import { DEFAULT_MUSIC, envelope, MusicSettings, sameSettings } from "../music";
import { MusicPanel } from "./MusicPanel";

interface Props {
  job: Job;
  onJob: (job: Job) => void;
}

/** The finished highlight (clips joined), plus background music edited on that same timeline. */
export function OutputPanel({ job, onJob }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const resume = useRef<{ time: number; play: boolean } | null>(null); // kept across a player source switch
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const applied = job.music ?? DEFAULT_MUSIC;
  const [settings, setSettings] = useState<MusicSettings>(applied);
  const [selected, setSelected] = useState<number | null>(null);
  const [preview, setPreview] = useState(false);
  const [musicRev, setMusicRev] = useState(0);
  const [baseWave, setBaseWave] = useState<Waveform | null>(null);
  const [musicWave, setMusicWave] = useState<Waveform | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const hasMusic = !!job.music_name;
  const mixing = job.status === "mixing";
  const duration = job.output_duration ?? baseWave?.duration ?? 0;
  const dirty = hasMusic && (!job.music_applied || !sameSettings(settings, applied));
  const previewing = preview && hasMusic && !mixing;
  const points = useMemo(() => envelope(settings, duration), [settings, duration]);

  // adopt the server's settings when they change there (applied, cut by a re-render, other job)
  const appliedKey = JSON.stringify(job.music);
  useEffect(() => {
    setSettings(job.music ?? DEFAULT_MUSIC);
    setSelected((s) => (s !== null && s < (job.music?.ranges.length ?? 0) ? s : null));
  }, [job.id, appliedKey]);

  // server-side errors of the music step (status stays "done")
  useEffect(() => setError(job.error), [job.error]);

  useEffect(() => {
    setBaseWave(null);
    api.waveform(job.id, "base").then(setBaseWave).catch(() => undefined);
  }, [job.id, job.output_rev]);

  useEffect(() => {
    setMusicWave(null);
    if (hasMusic) api.waveform(job.id, "music").then(setMusicWave).catch(() => undefined);
  }, [job.id, job.music_name, musicRev]);

  // editing switches to the live preview; a finished apply switches back to the real result
  useEffect(() => { if (dirty) setPreview(true); }, [dirty]);
  const lastStatus = useRef(job.status);
  useEffect(() => {
    if (lastStatus.current === "mixing" && job.status === "done" && !job.error) setPreview(false);
    lastStatus.current = job.status;
  }, [job.status, job.error]);

  useMusicPreview(video, {
    enabled: previewing,
    url: hasMusic ? api.musicUrl(job.id, `${job.music_name}-${musicRev}`) : null,
    points,
    base: settings.volume,
    duration,
    gainDb: musicWave?.gain_db ?? 0,
  });

  // the preview plays the render without music (the live music goes on top); otherwise the real result
  const src = api.outputUrl(job.id, false, job.output_rev, previewing);
  const lastSrc = useRef(src);
  if (lastSrc.current !== src) {
    const v = video.current;
    if (v) resume.current = { time: v.currentTime, play: !v.paused };
    lastSrc.current = src;
  }

  useEffect(() => {
    const v = video.current;
    if (v) v.muted = previewing && settings.mode === "replace"; // "music only": hear what it will be
  }, [previewing, settings.mode]);

  // smooth playhead while playing (timeupdate alone only fires ~4 times a second)
  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    const tick = () => {
      if (video.current) setTime(video.current.currentTime);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing]);

  const seek = (t: number) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = Math.min(Math.max(0, t), duration);
    setTime(v.currentTime);
  };
  const playFrom = (t: number) => {
    seek(t);
    void video.current?.play();
  };

  const run = async (fn: () => Promise<Job>) => {
    setBusy(true);
    setError(null);
    try {
      onJob(await fn());
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card">
      <h2>3. 완성된 영상</h2>
      <video
        ref={video} controls src={src}
        onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
        onSeeked={(e) => setTime(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => {
          const r = resume.current;
          resume.current = null;
          if (!r) return;
          e.currentTarget.currentTime = r.time;
          if (r.play) void e.currentTarget.play();
        }}
      />
      {hasMusic && (
        <p className={`listening${previewing ? " preview" : ""}`}>
          {previewing ? "🎧 미리듣기 중: 적용 전 설정을 실시간으로 들려줍니다" : "▶ 적용된 결과를 재생 중입니다"}
        </p>
      )}
      <a className="primary btn" href={api.outputUrl(job.id, true, job.output_rev)}>다운로드</a>

      <MusicPanel
        job={job} settings={settings} onSettings={setSettings} selected={selected} onSelect={setSelected}
        duration={duration} time={time} points={points} baseWave={baseWave} musicWave={musicWave}
        dirty={dirty} busy={busy} error={error} preview={preview} onPreview={setPreview}
        onSeek={seek} onPlayFrom={playFrom}
        onPickMusic={async (file) => {
          if (await run(() => api.uploadMusic(job.id, file))) {
            setMusicRev((r) => r + 1);
            setPreview(true);
          }
        }}
        onRemoveMusic={() => void run(() => api.deleteMusic(job.id))}
        onApply={() => void run(() => api.applyMusic(job.id, settings))}
      />
    </section>
  );
}
