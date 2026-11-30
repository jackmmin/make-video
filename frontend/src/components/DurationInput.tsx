interface Props {
  seconds: number | null;
  onChange: (seconds: number | null) => void;
}

/** Minutes + seconds entry. Empty fields mean "not set yet" (null). */
export function DurationInput({ seconds, onChange }: Props) {
  const min = seconds === null ? "" : String(Math.floor(seconds / 60));
  const sec = seconds === null ? "" : String(Math.round(seconds % 60));

  const update = (m: string, s: string) => {
    if (m === "" && s === "") return onChange(null);
    const total = Math.max(0, Number(m || 0)) * 60 + Math.min(59, Math.max(0, Number(s || 0)));
    onChange(Number.isFinite(total) ? total : null);
  };

  return (
    <span className="duration">
      <input type="number" min={0} step={1} value={min} placeholder="0" onChange={(e) => update(e.target.value, sec)} />
      분
      <input type="number" min={0} max={59} step={1} value={sec} placeholder="0" onChange={(e) => update(min, e.target.value)} />
      초
    </span>
  );
}
