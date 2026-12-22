export type PublicReadDraft = {
  enabled: boolean;
  dailyLimit: string;
  cacheSeconds: string;
};
export const initialPublicRead: PublicReadDraft = {
  enabled: false,
  dailyLimit: "100",
  cacheSeconds: "30",
};

function bounded(value: string, min: number, max: number) {
  return (
    /^\d+$/.test(value) &&
    Number.isSafeInteger(Number(value)) &&
    Number(value) >= min &&
    Number(value) <= max
  );
}

export function publicReadProblems(draft: PublicReadDraft): string[] {
  if (!draft.enabled) return [];
  const errors = [];
  if (!bounded(draft.dailyLimit, 1, 500))
    errors.push("Enter a daily public lookup limit from 1 to 500.");
  if (!bounded(draft.cacheSeconds, 15, 300))
    errors.push("Enter a cache duration from 15 to 300 seconds.");
  return errors;
}

export function publicReadEntry(draft: PublicReadDraft) {
  if (!draft.enabled) return {};
  if (publicReadProblems(draft).length)
    throw new Error("Fix public lookup limits first.");
  return {
    public_read: {
      daily_limit: Number(draft.dailyLimit),
      cache_seconds: Number(draft.cacheSeconds),
    },
  };
}
