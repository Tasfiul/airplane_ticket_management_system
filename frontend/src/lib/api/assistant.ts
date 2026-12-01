import { apiClient } from './client';
import type {
  AssistantChatResponse,
  AssistantSessionResponse,
} from '../types/assistant';
import type { BookingResponse } from '../types/booking';

function mapSuggestedFlights(flights: any[]) {
  return (flights || []).map((f: any) => ({
    flight_id: f.flight_id,
    flight_number: f.flight_number,
    plane_id: f.plane_id,
    origin: f.departure_airport || f.origin,
    destination: f.arrival_airport || f.destination,
    departure_airport: f.departure_airport,
    arrival_airport: f.arrival_airport,
    departure_time: f.departure_time,
    arrival_time: f.arrival_time,
    status: f.status,
    base_price: f.base_price || 150.0,
  }));
}

export const assistantApi = {
  chat: async (payload: { session_id?: string | null; message: string }): Promise<AssistantChatResponse> => {
    const res = await apiClient<any>('/api/v1/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({
        session_id: payload.session_id || null,
        message: payload.message,
      }),
    });

    return {
      ...res,
      flights_suggested: mapSuggestedFlights(res.flights_suggested || []),
    };
  },

  getSession: async (sessionId: string): Promise<AssistantSessionResponse> => {
    const res = await apiClient<any>(`/api/v1/assistant/sessions/${encodeURIComponent(sessionId)}`);
    return {
      ...res,
      flights_suggested: mapSuggestedFlights(res.flights_suggested || []),
    };
  },

  deleteSession: (sessionId: string) =>
    apiClient<{ deleted: boolean; session_id: string }>(
      `/api/v1/assistant/sessions/${encodeURIComponent(sessionId)}`,
      { method: 'DELETE' }
    ),

  confirmPurchase: (payload: { session_id: string; confirmation_id: string }) =>
    apiClient<BookingResponse>('/api/v1/assistant/confirm', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  cancelHold: (payload: { session_id: string; confirmation_id?: string | null }) =>
    apiClient<{ released: boolean; message: string }>('/api/v1/assistant/cancel-hold', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
