export type BookingStatus = 'PENDING' | 'CONFIRMED' | 'PAID' | 'CANCELLED';

export interface TicketSummary {
  ticket_id: number;
  ticket_code?: string;
  flight_seat_id?: number;
  seat_number?: string;
  cabin_class?: string;
  passenger_name: string;
  price?: string | number;
  price_paid?: string | number;
  ticket_url?: string;
  status?: string;
}

export interface BookingResponse {
  booking_id: number;
  booking_code: string;
  customer_id: number;
  flight_id?: number;
  status: BookingStatus | string;
  total_amount?: string | number;
  total_price?: string | number;
  receipt_url?: string | null;
  created_at: string;
  tickets: TicketSummary[];
}

export interface BookingInitiateResponse {
  event_id: string;
  status: string;
  message: string;
}

export interface TicketItemPayload {
  flight_seat_id: number;
  passenger_name: string;
  price: number;
}

export interface BookingCreatePayload {
  customer_id: number;
  hold_token?: string | null;
  tickets: TicketItemPayload[];
  // Backwards compatibility fields for single ticket callers:
  flight_id?: number;
  flight_seat_id?: number;
  passenger_name?: string;
  passenger_email?: string;
  price?: number;
}
