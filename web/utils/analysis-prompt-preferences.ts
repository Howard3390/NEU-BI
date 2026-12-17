import { STORAGE_USERINFO_KEY } from '@/utils/constants/index';

export const ANALYSIS_CONCLUSION_MAX_LENGTH = 1000;

export interface AnalysisPromptPreferences {
  report_conclusion: string;
}

const emptyPreferences: AnalysisPromptPreferences = { report_conclusion: '' };

function preferenceKey(storage: Storage): string {
  try {
    const user = JSON.parse(storage.getItem(STORAGE_USERINFO_KEY) || 'null');
    if (typeof user?.user_id === 'string' || typeof user?.user_id === 'number') {
      return 'dbgpt.analysis-prompt.user.' + user.user_id;
    }
  } catch {
    // Use the local profile if the stored login information is unavailable.
  }
  return 'dbgpt.analysis-prompt.local';
}

function normalize(value?: Partial<AnalysisPromptPreferences> | null): AnalysisPromptPreferences {
  return {
    report_conclusion:
      typeof value?.report_conclusion === 'string'
        ? value.report_conclusion.trim().slice(0, ANALYSIS_CONCLUSION_MAX_LENGTH)
        : '',
  };
}

export function getAnalysisPromptPreferences(): AnalysisPromptPreferences {
  try {
    const storage = window.localStorage;
    return normalize(JSON.parse(storage.getItem(preferenceKey(storage)) || 'null'));
  } catch {
    return { ...emptyPreferences };
  }
}

export function saveAnalysisPromptPreferences(preferences: AnalysisPromptPreferences): void {
  const storage = window.localStorage;
  storage.setItem(preferenceKey(storage), JSON.stringify(normalize(preferences)));
}

export function analysisPromptRequestFields(): { analysis_prompt?: AnalysisPromptPreferences } {
  const preferences = getAnalysisPromptPreferences();
  return preferences.report_conclusion ? { analysis_prompt: preferences } : {};
}
