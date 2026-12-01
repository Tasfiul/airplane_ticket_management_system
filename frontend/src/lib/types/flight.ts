export interface Airport {
  code: string;
  name: string;
  city: string;
  country?: string;
  airport_code?: string;
}

export interface FeaturedRoute {
  origin: string;
  destination: string;
  daily_flights_count: number;
  origin_city: string;
  destination_city: string;
}

export type FlightStatus = 'SCHEDULED' | 'BOARDING' | 'DEPARTED' | 'ARRIVED' | 'CANCELLED';

export interface Flight {
  flight_id: number;
  flight_number: string;
  plane_id?: number;
  origin: string;
  destination: string;
  departure_airport?: string;
  arrival_airport?: string;
  departure_time: string;
  arrival_time: string;
  base_price: string | number;
  status: FlightStatus | string;
  available_seats_count?: number;
}

export interface FlightSearchParams {
  origin: string;
  destination: string;
  departure_date?: string;
  page?: number;
  page_size?: number;
}

export interface FlightSearchResponse {
  items: Flight[];
  total: number;
  page: number;
  page_size: number;
  pages?: number;
  results?: Flight[];
}

export type SeatStatus = 'AVAILABLE' | 'HELD' | 'BOOKED';
export type CabinClass = 'FIRST' | 'BUSINESS' | 'ECONOMY';

export interface FlightSeat {
  flight_seat_id: number;
  seat_id: number;
  seat_number: string;
  cabin_class?: CabinClass | string;
  seat_class?: string;
  status: SeatStatus | string;
  price_multiplier?: number;
  final_price?: number;
  row_number?: number;
  column_letter?: string;
}

export interface SeatHoldRequest {
  flight_seat_ids: number[];
  hold_duration_seconds?: number;
}

export interface SeatHoldResponse {
  hold_token: string;
  flight_id: number;
  flight_seat_ids: number[];
  expires_at: string;
  hold_duration_seconds: number;
  message: string;
  expires_in_seconds?: number;
}
