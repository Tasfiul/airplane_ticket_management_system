import type { BookingResponse } from './booking';
import type { Flight } from './flight';

export interface AssistantHistoryItem {
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
}

export interface PendingSeatItem {
  flight_seat_id: number;
  seat_number: string;
  cabin_class: string;
  passenger_name: string;
  price: string | number;
}

export interface PendingTicketLegSummary {
  flight_id: number;
  flight_number: string;
  departure_airport: string;
  arrival_airport: string;
  departure_time: string;
  arrival_time: string;
  hold_token: string;
  seats: PendingSeatItem[];
}

export interface PendingPurchasePublic {
  confirmation_id: string;
  customer_id: number;
  expires_at: string;
  total_amount: string | number;
  status: 'AWAITING_CONFIRMATION' | 'CONFIRMED' | 'CANCELLED' | 'EXPIRED';
  legs: PendingTicketLegSummary[];
}

export interface AssistantChatResponse {
  session_id: string;
  reply: string;
  tool_calls_executed: string[];
  pending_purchase: PendingPurchasePublic | null;
  confirmed_booking: BookingResponse | null;
  flights_suggested: Flight[];
}

export interface AssistantSessionResponse {
  session_id: string;
  messages: AssistantHistoryItem[];
  pending_purchase: PendingPurchasePublic | null;
  last_confirmed_booking: BookingResponse | null;
  flights_suggested?: Flight[];
}
