import type { LanguageSetting } from '@/i18n';
import { MIN_TEXT_LENGTH_DEFAULT, SERVER_URL_DEFAULT } from '@/sections';
import { create } from 'zustand';
import { ChromeLocalStorage } from 'zustand-chrome-storage';
import { createJSONStorage, persist } from 'zustand/middleware';

interface State {
  detectEnabled: boolean;
  minTextLength: number;
  language: LanguageSetting;
  serverUrl: string;
  setDetectEnabled: (detectEnabled: boolean) => void;
  setMinTextLength: (minTextLength: number) => void;
  setLanguage: (language: LanguageSetting) => void;
  setServerUrl: (serverUrl: string) => void;
}

export const useSettingsStore = create(
  persist<State>(
    (set) => ({
      detectEnabled: false,
      minTextLength: MIN_TEXT_LENGTH_DEFAULT,
      language: 'auto',
      serverUrl: SERVER_URL_DEFAULT,
      setDetectEnabled: (detectEnabled) => set({ detectEnabled }),
      setMinTextLength: (minTextLength) => set({ minTextLength }),
      setLanguage: (language) => set({ language }),
      setServerUrl: (serverUrl) => set({ serverUrl }),
    }),
    {
      name: 'settings-storage',
      storage: createJSONStorage(() => ChromeLocalStorage),
    },
  ),
);
