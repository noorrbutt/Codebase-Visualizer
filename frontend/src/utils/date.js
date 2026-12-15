export function parseApiDate(value) {
  const isIsoDateTime = typeof value === "string"
    && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(value);
  return new Date(isIsoDateTime ? `${value}Z` : value);
}

export function formatRelativeTime(value) {
  if (!value) return null;
  const timestamp = parseApiDate(value).getTime();
  if (!Number.isFinite(timestamp)) return null;
  const elapsedSeconds = Math.max(0, (Date.now() - timestamp) / 1000);
  if (elapsedSeconds < 60) return "just now";

  const units = [
    ["year", 31_536_000],
    ["month", 2_592_000],
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  const [unit, secondsPerUnit] = units.find(([, seconds]) => elapsedSeconds >= seconds);
  return new Intl.RelativeTimeFormat(undefined, { numeric: "auto" })
    .format(-Math.floor(elapsedSeconds / secondsPerUnit), unit);
}
