import { useEffect, useRef, useState } from "react";
import { fmtTime, Job, Waveform } from "../api";
import {
  addRange, MODE_HELP, MODE_LABELS, MusicMode, MusicSettings, Point, rangeAt, setRangeEnd, setRangeStart,
  VolumeRange,
} from "../music";
import { MusicLane } from "./MusicLane";

interface Props {
  job: Job;
  settings: MusicSettings;
  onSettings: (s: MusicSettings) => void;
  selected: number | null;
  onSelect: (i: number | null) => void;
  duration: number;
  time: number;
  points: Point[];
  baseWave: Waveform | null;
  musicWave: Waveform | null;
  dirty: boolean;
  busy: boolean;
  error: string | null;
  preview: boolean;
  onPreview: (on: boolean) => void;
  onSeek: (t: number) => void;
  onPlayFrom: (t: number) => void;
  onPickMusic: (file: File) => void;
  onRemoveMusic: () => void;
  onApply: () => void;
}

const pctText = (v: number) => `${Math.round(v * 100)}%`;
const AUDIO_EXT = /\.(mp3|m4a|aac|wav|flac|ogg|oga|opus|wma|aiff?|mp4|webm)$/i;

/** Number box that commits on Enter / leaving the field, so typing "1" on the way to "12" doesn't jump. */
function NumberField({ value, onCommit, step = 0.1, min = 0, label }: {
  value: number; onCommit: (v: number) => void; step?: number; min?: number; label: string;
}) {
  const [text, setText] = useState(value.toFixed(1));
  const focused = useRef(false);
  useEffect(() => { if (!focused.current) setText(value.toFixed(1)); }, [value]);
  const commit = () => {
    const v = Number(text);
    if (Number.isFinite(v)) onCommit(Math.max(min, v));
    else setText(value.toFixed(1));
  };
  return (
    <input
      className="time" type="number" step={step} min={min} value={text} aria-label={label}
      onFocus={() => { focused.current = true; }}
      onBlur={() => { focused.current = false; commit(); }}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

export function MusicPanel(p: Props) {
  const { job, settings, selected, duration, time } = p;
  const fileInput = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const hasMusic = !!job.music_name;
  const mixing = job.status === "mixing";
  const ranges = settings.ranges;
  const sel = selected !== null ? ranges[selected] : undefined;

  const setRanges = (next: VolumeRange[]) => p.onSettings({ ...settings, ranges: next });
  const patchRange = (i: number, changes: Partial<VolumeRange>) =>
    setRanges(ranges.map((r, j) => (j === i ? { ...r, ...changes } : r)));
  const removeRange = (i: number) => {
    setRanges(ranges.filter((_, j) => j !== i));
    p.onSelect(null);
  };
  const add = () => {
    const made = addRange(ranges, time, duration);
    if (!made) {
      setNotice(rangeAt(ranges, time) >= 0 ? "재생 위치가 이미 다른 구간 안에 있습니다" : "이 위치에는 구간을 넣을 공간이 없습니다");
      return;
    }
    setNotice(null);
    setRanges(made.ranges);
    p.onSelect(made.index);
  };

  // Delete / Backspace removes the selected range (not while typing in a field)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (selected === null || !(e.key === "Delete" || e.key === "Backspace")) return;
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      e.preventDefault();
      removeRange(selected);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="music">
      <h3>배경음악</h3>
      <input
        ref={fileInput} type="file" hidden accept="audio/*,.mp3,.m4a,.aac,.wav,.flac,.ogg,.opus"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          if (!f.type.startsWith("audio/") && !AUDIO_EXT.test(f.name)) return setNotice(`${f.name}: 음악 파일이 아닙니다`);
          setNotice(null);
          p.onPickMusic(f);
        }}
      />
      <div className="music-file">
        {hasMusic ? (
          <>
            <span className="name" title={job.music_name ?? ""}>🎵 {job.music_name}</span>
            <button disabled={p.busy || mixing} onClick={() => fileInput.current?.click()}>다른 곡으로</button>
            <button className="icon delete" disabled={p.busy || mixing} onClick={p.onRemoveMusic} title="음악 빼기">✕</button>
          </>
        ) : (
          <button disabled={p.busy || mixing} onClick={() => fileInput.current?.click()}>🎵 음악 파일 선택</button>
        )}
      </div>
      {notice && <p className="warn">⚠ {notice}</p>}

      {hasMusic && (
        <>
          <div className="music-controls">
            <div className="field">
              믹스 방식
              <div className="segmented">
                {(Object.keys(MODE_LABELS) as MusicMode[]).map((m) => (
                  <button key={m} className={settings.mode === m ? "on" : ""} onClick={() => p.onSettings({ ...settings, mode: m })}>
                    {MODE_LABELS[m]}
                  </button>
                ))}
              </div>
              <small>{MODE_HELP[settings.mode]}</small>
            </div>
            <label>
              전체 음악 볼륨 <b>{pctText(settings.volume)}</b>
              <input
                type="range" min={0} max={1} step={0.01} value={settings.volume}
                onChange={(e) => p.onSettings({ ...settings, volume: Number(e.target.value) })}
              />
              <small>구간 밖에서 쓰는 볼륨입니다.</small>
            </label>
          </div>

          <div className="lane-head">
            <span>음악 볼륨 구간 <small>· 완성본 {fmtTime(duration)} 기준</small></span>
            <label className="check">
              <input type="checkbox" checked={p.preview} onChange={(e) => p.onPreview(e.target.checked)} />
              적용 전 미리듣기
            </label>
          </div>
          <MusicLane
            duration={duration} time={time} ranges={ranges} selected={selected} points={p.points}
            base={settings.volume} baseWave={p.baseWave} musicWave={p.musicWave}
            onSeek={p.onSeek} onSelect={p.onSelect} onRanges={setRanges}
          />
          <small>
            구간을 끌어 옮기고, 양 끝을 끌어 길이를 바꿉니다. 빈 곳을 누르면 그 위치로 이동합니다. 노란 선이 음악 볼륨입니다.
          </small>
          <div className="lane-tools">
            <button onClick={add}>＋ 재생 위치에 구간 추가</button>
            <button disabled={!sel} onClick={() => selected !== null && setRanges(setRangeStart(ranges, selected, time, duration))}>
              ⇤ 시작을 재생 위치로
            </button>
            <button disabled={!sel} onClick={() => selected !== null && setRanges(setRangeEnd(ranges, selected, time, duration))}>
              끝을 재생 위치로 ⇥
            </button>
          </div>

          {ranges.length > 0 && (
            <table className="ranges">
              <thead>
                <tr><th>#</th><th>시작(초)</th><th>끝(초)</th><th>볼륨</th><th>페이드(초)</th><th /></tr>
              </thead>
              <tbody>
                {ranges.map((r, i) => (
                  <tr key={i} className={i === selected ? "on" : ""} onClick={() => p.onSelect(i)}>
                    <td>{i + 1}</td>
                    <td>
                      <NumberField label={`${i + 1}번 구간 시작`} value={r.start}
                        onCommit={(v) => setRanges(setRangeStart(ranges, i, v, duration))} />
                    </td>
                    <td>
                      <NumberField label={`${i + 1}번 구간 끝`} value={r.end}
                        onCommit={(v) => setRanges(setRangeEnd(ranges, i, v, duration))} />
                    </td>
                    <td className="vol">
                      <input
                        type="range" min={0} max={1} step={0.01} value={r.volume} aria-label={`${i + 1}번 구간 볼륨`}
                        onChange={(e) => patchRange(i, { volume: Number(e.target.value) })}
                      />
                      <span>{pctText(r.volume)}</span>
                    </td>
                    <td>
                      <NumberField label={`${i + 1}번 구간 페이드`} value={r.fade}
                        onCommit={(v) => patchRange(i, { fade: Math.min(10, v) })} />
                    </td>
                    <td className="actions">
                      <button className="icon" title="구간 1초 전부터 재생" onClick={(e) => { e.stopPropagation(); p.onPlayFrom(r.start - 1); }}>▶</button>
                      <button className="icon" title="구간 삭제" onClick={(e) => { e.stopPropagation(); removeRange(i); }}>✕</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {job.music_warning && <p className="warn">⚠ {job.music_warning}</p>}
          {p.error && <p className="error">{p.error}</p>}
          <div className="apply-row">
            <button className="primary" disabled={!p.dirty || p.busy || mixing} onClick={p.onApply}>
              {mixing ? "음악 적용 중..." : "음악 적용"}
            </button>
            <small>
              {mixing ? "영상은 그대로 두고 소리만 다시 만듭니다. 몇 초면 끝납니다."
                : p.dirty ? "적용하지 않은 변경이 있습니다. 다운로드 파일에는 적용한 뒤에 반영됩니다."
                  : "적용된 상태입니다."}
            </small>
          </div>
        </>
      )}
    </div>
  );
}
