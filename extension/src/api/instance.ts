import { getT } from '@/i18n';
import { useSettingsStore } from '@/stores';
import axios, { AxiosError } from 'axios';

export const apiInstance = axios.create();

apiInstance.interceptors.request.use(async (config) => {
  // the service worker's store does not follow changes made in the popup, so re-read it
  await useSettingsStore.persist.rehydrate();
  config.baseURL = useSettingsStore.getState().serverUrl;
  return config;
});

apiInstance.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error instanceof AxiosError) {
      const t = getT();
      const message =
        (error.status && t.errors[error.status as keyof typeof t.errors]) || t.analyze.failed;

      throw new AxiosError(message, error.code, error.config, error.request, error.response);
    }

    return Promise.reject(error);
  },
);
