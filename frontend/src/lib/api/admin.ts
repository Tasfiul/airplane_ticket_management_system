import { apiClient } from './client';
import type { Flight } from '../types/flight';

export interface AdminOverview {
  admin_email: string;
  total_users: number;
  total_admins: number;
  total_planes: number;
  total_flights: number;
  scheduled_flights: number;
  total_bookings: number;
  active_tickets: number;
}

export interface Plane {
  plane_id: number;
  tail_number: string;
  model: string;
  total_seats: number;
}

export interface PlaneListResponse {
  planes: Plane[];
  total: number;
  page: number;
  page_size: number;
}

export const adminApi = {
  getOverview: () => apiClient<AdminOverview>('/api/v1/admin/overview'),

  getMetrics: () => apiClient<any>('/api/v1/admin/metrics'),

  listPlanes: (page = 1, pageSize = 20) =>
    apiClient<PlaneListResponse>(`/api/v1/admin/planes?page=${page}&page_size=${pageSize}`),

  createPlane: (payload: { tail_number: string; model: string; total_seats: number }) =>
    apiClient<Plane>('/api/v1/admin/planes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createFlight: (payload: {
    flight_number: string;
    plane_id: number;
    departure_airport: string;
    arrival_airport: string;
    departure_time: string;
    arrival_time: string;
    status?: string;
  }) =>
    apiClient<Flight>('/api/v1/flights', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateFlightStatus: (flightId: number, status: string) =>
    apiClient<{ flight_id: number; flight_number: string; status: string }>(
      `/api/v1/flights/${flightId}/status`,
      {
        method: 'PATCH',
        body: JSON.stringify({ status }),
      }
    ),
};
