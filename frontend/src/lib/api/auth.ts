import { apiClient } from './client';
import type { AuthTokenResponse, Customer } from '../types/customer';

export const authApi = {
  login: (credentials: { email: string; password: string }) =>
    apiClient<AuthTokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    }),

  register: (payload: {
    first_name: string;
    last_name: string;
    email: string;
    password: string;
    city?: string;
    country?: string;
    date_of_birth?: string;
  }) =>
    apiClient<Customer>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({
        first_name: payload.first_name,
        last_name: payload.last_name,
        email: payload.email,
        password: payload.password,
        city: payload.city || 'Dallas',
        country: payload.country || 'USA',
        date_of_birth: payload.date_of_birth || '1995-01-01',
      }),
    }),

  getProfile: () => apiClient<Customer>('/api/v1/customers/me'),

  updateProfile: (payload: Partial<Customer>) =>
    apiClient<Customer>('/api/v1/customers/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
};
