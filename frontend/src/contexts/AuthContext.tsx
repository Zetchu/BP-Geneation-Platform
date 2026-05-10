/**
 * AuthContext — central auth state for the SPA.
 *
 * On mount: hits `GET /auth/me` to find out who we are. If 401, sets
 * `user=null` and renders the public surface. If 200, stores the user
 * and (for entrepreneurs/investors) their profile.
 *
 * JWT is in an HttpOnly cookie — we never touch it directly.
 *
 * Exposes:
 *   const { user, profile, loading, login, signup, logout, refresh } = useAuth();
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import axios, { type AxiosError } from 'axios';

const BACKEND_URL = import.meta.env.VITE_API_URL || '';
const API_KEY = import.meta.env.VITE_STUDIO_API_KEY || '';

const authApi = axios.create({
  baseURL: `${BACKEND_URL}/api/v1`,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  },
});

export type Role = 'entrepreneur' | 'investor' | 'admin';

export interface AuthUser {
  id: string;
  email: string | null;
  role: Role;
  profile_id: string | null;
  profile_label: 'Entrepreneur' | 'Investor' | null;
  auth_mode: 'jwt' | 'service';
}

export interface EntrepreneurProfile {
  id: string;
  name: string;
  company?: string | null;
  industry?: string | null;
  description?: string | null;
}

export interface InvestorProfile {
  id: string;
  name: string;
  firm?: string | null;
  thesis_md?: string | null;
}

export type AnyProfile = EntrepreneurProfile | InvestorProfile | null;

export interface SignupPayload {
  email: string;
  password: string;
  role: Role;
  name?: string;
  company?: string;
  industry?: string;
  description?: string;
  firm?: string;
  thesis_md?: string;
}

interface AuthState {
  user: AuthUser | null;
  profile: AnyProfile;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (payload: SignupPayload) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [profile, setProfile] = useState<AnyProfile>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const r = await authApi.get('/auth/me');
      const u: AuthUser = {
        id: r.data.id,
        email: r.data.email ?? null,
        role: r.data.role,
        profile_id: r.data.profile_id ?? null,
        profile_label: r.data.profile_label ?? null,
        auth_mode: r.data.auth_mode ?? 'jwt',
      };
      setUser(u);
      setProfile((r.data.profile as AnyProfile) ?? null);
    } catch (err) {
      const e = err as AxiosError;
      if (e.response?.status === 401) {
        setUser(null);
        setProfile(null);
      } else {
        // network / server error — leave any prior state but stop the spinner
        console.error('Auth refresh failed:', e.message);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const login = useCallback(
    async (email: string, password: string) => {
      await authApi.post('/auth/login', { email, password });
      await refresh();
    },
    [refresh],
  );

  const signup = useCallback(
    async (payload: SignupPayload) => {
      await authApi.post('/auth/signup', payload);
      await refresh();
    },
    [refresh],
  );

  const logout = useCallback(async () => {
    try {
      await authApi.post('/auth/logout');
    } catch {
      // ignore — even if the call fails we want to clear local state
    }
    setUser(null);
    setProfile(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({ user, profile, loading, login, signup, logout, refresh }),
    [user, profile, loading, login, signup, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside <AuthProvider>');
  }
  return ctx;
}
