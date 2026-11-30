export async function getAnalysisError(response) {
  let detail;
  try {
    const body = await response.json();
    detail = body?.detail;
  } catch {
    detail = null;
  }

  if (response.status === 429) {
    return { message: "AI budget used up", rateLimited: true };
  }

  const detailMessage = typeof detail === "string"
    ? detail
    : Array.isArray(detail)
      ? detail.map((item) => item?.msg).filter(Boolean).join("; ")
      : "";

  return {
    message: detailMessage || response.statusText || `Analysis failed (${response.status})`,
    rateLimited: false,
  };
}