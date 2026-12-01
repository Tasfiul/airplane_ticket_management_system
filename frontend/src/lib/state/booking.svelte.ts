import type { Flight, FlightSeat } from '../types/flight';
import type { BookingResponse } from '../types/booking';
import { flightsApi } from '../api/flights';

const STORAGE_KEY = 'skypal_active_seat_hold';

class ActiveBookingState {
  // Outbound Leg
  outboundFlight = $state<Flight | null>(null);
  outboundSeats = $state<FlightSeat[]>([]);
  outboundHoldToken = $state<string | null>(null);

  // Return Leg (for Round-Trip)
  returnFlight = $state<Flight | null>(null);
  returnSeats = $state<FlightSeat[]>([]);
  returnHoldToken = $state<string | null>(null);

  isRoundTrip = $derived(!!this.returnFlight);

  // Backward-compatible aliases:
  selectedFlight = $derived(this.outboundFlight);
  selectedSeats = $derived([...this.outboundSeats, ...this.returnSeats]);
  selectedSeat = $derived(this.selectedSeats.length > 0 ? this.selectedSeats[0] : null);

  holdExpiresAt = $state<number | null>(null); // epoch ms
  secondsRemaining = $state<number>(0);

  holdToken = $derived.by(() => {
    const tokens = [this.outboundHoldToken, this.returnHoldToken].filter(Boolean);
    return tokens.length > 0 ? tokens.join(',') : null;
  });

  isHolding = $derived(
    !!(this.outboundHoldToken || this.returnHoldToken) &&
    this.secondsRemaining > 0 &&
    (this.outboundSeats.length > 0 || this.returnSeats.length > 0)
  );

  totalHoldPrice = $derived(
    [...this.outboundSeats, ...this.returnSeats].reduce(
      (sum, s) => sum + (Number(s.final_price) || 185.0),
      0
    )
  );

  latestConfirmedBooking = $state<BookingResponse | null>(null);
  private timerInterval: any = null;

  constructor() {
    this.restoreFromStorage();
  }

  restoreFromStorage() {
    if (typeof window === 'undefined') return;
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      if (!raw) return;

      const data = JSON.parse(raw);
      if (data && data.holdExpiresAt) {
        const diff = Math.floor((data.holdExpiresAt - Date.now()) / 1000);
        if (diff > 0) {
          this.outboundFlight = data.outboundFlight || data.flight || null;
          this.outboundSeats = data.outboundSeats || data.seats || (data.seat ? [data.seat] : []);
          this.outboundHoldToken = data.outboundHoldToken || data.holdToken || null;

          this.returnFlight = data.returnFlight || null;
          this.returnSeats = data.returnSeats || [];
          this.returnHoldToken = data.returnHoldToken || null;

          this.holdExpiresAt = data.holdExpiresAt;
          this.secondsRemaining = diff;
          this.startTimer();
        } else {
          this.clearHold();
        }
      }
    } catch {
      this.clearHold();
    }
  }

  private persist() {
    if (typeof window === 'undefined') return;
    try {
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          outboundFlight: this.outboundFlight,
          outboundSeats: this.outboundSeats,
          outboundHoldToken: this.outboundHoldToken,
          returnFlight: this.returnFlight,
          returnSeats: this.returnSeats,
          returnHoldToken: this.returnHoldToken,
          holdExpiresAt: this.holdExpiresAt,
        })
      );
    } catch (e) {
      console.warn('Failed to persist seat hold to sessionStorage:', e);
    }
  }

  setLegHold(
    leg: 'outbound' | 'return',
    flight: Flight,
    seats: FlightSeat[] | FlightSeat,
    holdToken: string,
    expiresInSeconds = 120
  ) {
    const seatList = Array.isArray(seats) ? seats : [seats];
    if (leg === 'outbound') {
      this.outboundFlight = flight;
      this.outboundSeats = seatList;
      this.outboundHoldToken = holdToken;
    } else {
      this.returnFlight = flight;
      this.returnSeats = seatList;
      this.returnHoldToken = holdToken;
    }

    this.holdExpiresAt = Date.now() + expiresInSeconds * 1000;
    this.secondsRemaining = expiresInSeconds;
    this.persist();
    this.startTimer();
  }

  setOutboundFlight(flight: Flight | null) {
    this.outboundFlight = flight;
    this.persist();
  }

  setReturnFlight(flight: Flight | null) {
    this.returnFlight = flight;
    this.persist();
  }

  // Convenience compatibility method for single flight
  setHold(flight: Flight, seats: FlightSeat[] | FlightSeat, holdToken: string, expiresInSeconds = 120) {
    this.setLegHold('outbound', flight, seats, holdToken, expiresInSeconds);
  }

  setConfirmedBooking(booking: BookingResponse) {
    this.latestConfirmedBooking = booking;
    this.clearHold();
  }

  markBookingCancelled(bookingId: number) {
    if (this.latestConfirmedBooking?.booking_id === bookingId) {
      this.latestConfirmedBooking = {
        ...this.latestConfirmedBooking,
        status: 'CANCELLED',
        tickets: (this.latestConfirmedBooking.tickets || []).map((t) => ({
          ...t,
          status: 'CANCELLED',
        })),
      };
    }
  }

  /**
   * Prunes any locally tracked hold seats that are no longer HELD for this user on the server
   * (e.g., confirmed via AI assistant / another tab, or expired by TTL).
   */
  reconcileWithServerSeats(flightId: number, serverStatusBySeatId: Map<number, string>) {
    this._pruneSeats(flightId, (s) => serverStatusBySeatId.get(s.flight_seat_id) === 'HELD');
  }

  /**
   * Synchronizes local hold state when an SSE event transitions held seats to BOOKED or AVAILABLE.
   */
  handleExternalSeatUpdate(flightId: number, seatIds: Set<number>, status: string) {
    if (status !== 'BOOKED' && status !== 'AVAILABLE') return;
    this._pruneSeats(flightId, (s) => !seatIds.has(s.flight_seat_id));
  }

  private _pruneSeats(flightId: number, keepSeat: (seat: FlightSeat) => boolean) {
    let changed = false;

    if (this.outboundFlight?.flight_id === flightId && this.outboundSeats.length > 0) {
      const remainingOut = this.outboundSeats.filter(keepSeat);
      if (remainingOut.length !== this.outboundSeats.length) {
        this.outboundSeats = remainingOut;
        if (remainingOut.length === 0) {
          this.outboundHoldToken = null;
        }
        changed = true;
      }
    }

    if (this.returnFlight?.flight_id === flightId && this.returnSeats.length > 0) {
      const remainingRet = this.returnSeats.filter(keepSeat);
      if (remainingRet.length !== this.returnSeats.length) {
        this.returnSeats = remainingRet;
        if (remainingRet.length === 0) {
          this.returnHoldToken = null;
        }
        changed = true;
      }
    }

    if (!changed) return;

    if (this.outboundSeats.length === 0 && this.returnSeats.length === 0) {
      if (this.timerInterval) clearInterval(this.timerInterval);
      this.outboundHoldToken = null;
      this.returnHoldToken = null;
      this.holdExpiresAt = null;
      this.secondsRemaining = 0;
      if (typeof window !== 'undefined') {
        try {
          sessionStorage.removeItem(STORAGE_KEY);
        } catch {}
      }
      return;
    }
    this.persist();
  }

  private startTimer() {
    if (this.timerInterval) clearInterval(this.timerInterval);

    this.timerInterval = setInterval(() => {
      if (!this.holdExpiresAt) {
        this.clearHold();
        return;
      }
      const diff = Math.max(0, Math.floor((this.holdExpiresAt - Date.now()) / 1000));
      this.secondsRemaining = diff;
      if (diff <= 0) {
        this.releaseActiveHold();
      }
    }, 1000);
  }

  clearHold() {
    if (this.timerInterval) clearInterval(this.timerInterval);
    this.outboundFlight = null;
    this.outboundSeats = [];
    this.outboundHoldToken = null;

    this.returnFlight = null;
    this.returnSeats = [];
    this.returnHoldToken = null;

    this.holdExpiresAt = null;
    this.secondsRemaining = 0;

    if (typeof window !== 'undefined') {
      try {
        sessionStorage.removeItem(STORAGE_KEY);
      } catch {}
    }
  }

  async releaseLegHold(leg: 'outbound' | 'return') {
    const flightId = leg === 'outbound' ? this.outboundFlight?.flight_id : this.returnFlight?.flight_id;
    const token = leg === 'outbound' ? this.outboundHoldToken : this.returnHoldToken;

    if (leg === 'outbound') {
      this.outboundSeats = [];
      this.outboundHoldToken = null;
    } else {
      this.returnSeats = [];
      this.returnHoldToken = null;
    }
    this.persist();

    if (flightId && token) {
      try {
        await flightsApi.releaseSeat(flightId, token);
      } catch {}
    }

    if (this.outboundSeats.length === 0 && this.returnSeats.length === 0) {
      this.clearHold();
    }
  }

  /**
   * Releases the active seat holds in Redis via the atomic backend endpoint
   * and clears local state + sessionStorage.
   */
  async releaseActiveHold() {
    const outFlightId = this.outboundFlight?.flight_id;
    const outToken = this.outboundHoldToken;
    const retFlightId = this.returnFlight?.flight_id;
    const retToken = this.returnHoldToken;

    this.clearHold();

    const tasks = [];
    if (outFlightId && outToken) {
      tasks.push(flightsApi.releaseSeat(outFlightId, outToken).catch(() => {}));
    }
    if (retFlightId && retToken) {
      tasks.push(flightsApi.releaseSeat(retFlightId, retToken).catch(() => {}));
    }
    await Promise.all(tasks);
  }
}

export const activeBooking = new ActiveBookingState();
