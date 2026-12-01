import type { Flight } from '../types/flight';

class SearchMemoryState {
  origin = $state('');
  destination = $state('');
  departureDate = $state('');
  returnDate = $state('');
  tripType = $state<'oneway' | 'roundtrip'>('oneway');
  selectedOutboundFlight = $state<Flight | null>(null);
  selectedReturnFlight = $state<Flight | null>(null);

  setSearch(params: {
    origin: string;
    destination: string;
    departureDate?: string;
    returnDate?: string;
    tripType?: 'oneway' | 'roundtrip';
  }) {
    this.origin = params.origin;
    this.destination = params.destination;
    this.departureDate = params.departureDate ?? '';
    this.returnDate = params.returnDate ?? '';
    if (params.tripType) this.tripType = params.tripType;
  }
}

export const searchMemory = new SearchMemoryState();
