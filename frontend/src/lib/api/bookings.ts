import { apiClient } from './client';
import type { BookingCreatePayload, BookingInitiateResponse, BookingResponse } from '../types/booking';

export const bookingsApi = {
  createBookingSync: (payload: BookingCreatePayload) => {
    const tickets = payload.tickets?.length
      ? payload.tickets
      : [
          {
            flight_seat_id: payload.flight_seat_id!,
            passenger_name: payload.passenger_name || 'Passenger',
            price: payload.price || 185.00,
          },
        ];

    const body = {
      customer_id: payload.customer_id,
      hold_token: payload.hold_token || null,
      tickets,
    };
    return apiClient<BookingResponse>('/api/v1/bookings?async_ingest=false', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  createBookingAsync: (payload: BookingCreatePayload) => {
    const tickets = payload.tickets?.length
      ? payload.tickets
      : [
          {
            flight_seat_id: payload.flight_seat_id!,
            passenger_name: payload.passenger_name || 'Passenger',
            price: payload.price || 185.00,
          },
        ];

    const body = {
      customer_id: payload.customer_id,
      hold_token: payload.hold_token || null,
      tickets,
    };
    return apiClient<BookingInitiateResponse>('/api/v1/bookings?async_ingest=true', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  lookupBooking: (params: { booking_code: string; last_name?: string }) => {
    const search = new URLSearchParams();
    search.set('booking_code', params.booking_code);
    if (params.last_name) search.set('last_name', params.last_name);
    return apiClient<BookingResponse>(`/api/v1/bookings/lookup?${search.toString()}`);
  },

  getCustomerBookings: () => apiClient<BookingResponse[]>('/api/v1/customers/me/bookings'),

  cancelBooking: (bookingId: number) =>
    apiClient<{ message: string; booking_id: number; status: string }>(`/api/v1/bookings/${bookingId}/cancel`, {
      method: 'POST',
    }),

  getTicketPdfUrl: (ticketId: number) => `/api/v1/tickets/${ticketId}/pdf`,
};
