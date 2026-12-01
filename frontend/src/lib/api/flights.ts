import { apiClient } from './client';
import type { Airport, FeaturedRoute, Flight, FlightSeat, FlightSearchResponse, SeatHoldResponse } from '../types/flight';

export const flightsApi = {
  getAirports: async () => {
    const list = await apiClient<any[]>('/api/v1/flights/airports');
    return list.map((a) => ({
      code: a.code || a.airport_code,
      airport_code: a.code || a.airport_code,
      name: a.name,
      city: a.city,
      country: a.country || 'USA',
    })) as Airport[];
  },

  getFeaturedRoutes: () => apiClient<FeaturedRoute[]>('/api/v1/flights/featured-routes'),

  searchFlights: async (params: { origin: string; destination: string; departure_date?: string; min_departure_date?: string; page?: number; page_size?: number }): Promise<FlightSearchResponse> => {
    const search = new URLSearchParams();
    search.set('origin', params.origin);
    search.set('destination', params.destination);
    if (params.departure_date) search.set('departure_date', params.departure_date);
    if (params.min_departure_date) search.set('min_departure_date', params.min_departure_date);
    if (params.page) search.set('page', params.page.toString());
    if (params.page_size) search.set('page_size', params.page_size.toString());

    const res = await apiClient<any>(`/api/v1/flights/search?${search.toString()}`);
    const rawList: any[] = res.results || res.items || [];

    const items: Flight[] = rawList.map((f) => ({
      flight_id: f.flight_id,
      flight_number: f.flight_number,
      plane_id: f.plane_id,
      origin: f.departure_airport || f.origin || params.origin,
      destination: f.arrival_airport || f.destination || params.destination,
      departure_time: f.departure_time,
      arrival_time: f.arrival_time,
      status: f.status,
      base_price: f.base_price || 185.0,
      available_seats_count: f.available_seats_count ?? 184,
    }));

    return {
      items,
      results: items,
      total: res.total ?? items.length,
      page: res.page ?? 1,
      page_size: res.page_size ?? 10,
    };
  },

  getFlight: async (flightId: number): Promise<Flight> => {
    const f = await apiClient<any>(`/api/v1/flights/${flightId}`);
    return {
      flight_id: f.flight_id,
      flight_number: f.flight_number,
      plane_id: f.plane_id,
      origin: f.departure_airport || f.origin,
      destination: f.arrival_airport || f.destination,
      departure_time: f.departure_time,
      arrival_time: f.arrival_time,
      status: f.status,
      base_price: f.base_price || 185.0,
      available_seats_count: f.available_seats_count,
    };
  },

  getFlightSeats: async (flightId: number): Promise<FlightSeat[]> => {
    const list = await apiClient<any[]>(`/api/v1/flights/${flightId}/seats`);
    return list.map((s) => {
      const cabin = s.seat_class || s.cabin_class || 'ECONOMY';
      let price = 150.0;
      if (cabin === 'FIRST') price = 350.0;
      else if (cabin === 'BUSINESS') price = 250.0;
      else if (cabin === 'PREMIUM_ECONOMY') price = 200.0;

      return {
        flight_seat_id: s.flight_seat_id,
        seat_id: s.seat_id,
        seat_number: s.seat_number,
        cabin_class: cabin,
        seat_class: cabin,
        status: s.status,
        price_multiplier: s.price_multiplier || 1.0,
        final_price: s.final_price || price,
      };
    });
  },

  holdSeats: (
    flightId: number,
    payload: { flight_seat_ids: number[]; hold_duration_seconds?: number; hold_token?: string }
  ): Promise<SeatHoldResponse> =>
    apiClient<SeatHoldResponse>(`/api/v1/flights/${flightId}/seats/hold`, {
      method: 'POST',
      body: JSON.stringify({
        flight_seat_ids: payload.flight_seat_ids,
        hold_duration_seconds: payload.hold_duration_seconds || 120, // 2 minutes hold
        hold_token: payload.hold_token || null,
      }),
    }),

  holdSeat: (
    flightId: number,
    payload: { flight_seat_id: number; hold_duration_seconds?: number; hold_token?: string }
  ): Promise<SeatHoldResponse> =>
    flightsApi.holdSeats(flightId, {
      flight_seat_ids: [payload.flight_seat_id],
      hold_duration_seconds: payload.hold_duration_seconds,
      hold_token: payload.hold_token,
    }),

  releaseSeat: (flightId: number, holdToken: string) =>
    apiClient<{ message: string; flight_seat_id: number }>(`/api/v1/flights/${flightId}/seats/release?hold_token=${encodeURIComponent(holdToken)}`, {
      method: 'POST',
    }),
};
