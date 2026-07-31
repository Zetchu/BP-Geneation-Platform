/**
 * Attaches a response interceptor that bounces to /login on a 401 —
 * used on API clients that call authenticated endpoints, so an expired
 * session surfaces as a redirect instead of a wall of failed-request
 * toasts. Not attached to AuthContext's own client: a 401 from
 * `/auth/me` is the normal "not logged in yet" state, not an expiry.
 */

import type { AxiosInstance } from 'axios';
import axios from 'axios';

export function attachAuthRedirect(instance: AxiosInstance) {
  instance.interceptors.response.use(
    (response) => response,
    (error) => {
      if (axios.isAxiosError(error) && error.response?.status === 401) {
        const current = window.location.pathname + window.location.search;
        if (!current.startsWith('/login')) {
          window.location.assign(`/login?next=${encodeURIComponent(current)}`);
        }
      }
      return Promise.reject(error);
    },
  );
}
