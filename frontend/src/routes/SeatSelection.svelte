<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import { flightsApi } from '../lib/api/flights';
  import type { Flight, FlightSeat } from '../lib/types/flight';
  import { activeBooking } from '../lib/state/booking.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import { router } from '../lib/router/router.svelte';
  import { searchMemory } from '../lib/state/searchMemory.svelte';

  let { flightId, flight: initialFlight }: { flightId?: number; flight?: Flight } = $props();

  // Outbound & Return Flight state
  let outboundFlight = $state<Flight | null>(null);
  let returnFlight = $state<Flight | null>(null);
  let activeLeg = $state<'outbound' | 'return'>('outbound');

  let outboundSeats = $state<FlightSeat[]>([]);
  let returnSeats = $state<FlightSeat[]>([]);

  let isLoading = $state(true);
  let holdError = $state<string | null>(null);
  let isHolding = $state(false);
  let streamStatusByFlight = $state<Record<number, 'connecting' | 'live' | 'reconnecting'>>({});

  let streamSources = new Map<number, EventSource>();
  let isDestroyed = false;

  const effectiveFlightId = $derived(
    flightId || initialFlight?.flight_id || activeBooking.outboundFlight?.flight_id || 1
  );

  const isRoundTrip = $derived(!!returnFlight);
  const currentFlight = $derived(activeLeg === 'outbound' ? outboundFlight : returnFlight);
  const currentSeats = $derived(activeLeg === 'outbound' ? outboundSeats : returnSeats);
  const currentLegHeldSeats = $derived(
    activeLeg === 'outbound' ? activeBooking.outboundSeats : activeBooking.returnSeats
  );
  const currentStreamStatus = $derived(
    currentFlight ? streamStatusByFlight[currentFlight.flight_id] || 'connecting' : 'connecting'
  );

  function updateLegSeats(
    leg: 'outbound' | 'return',
    updater: (seats: FlightSeat[]) => FlightSeat[]
  ) {
    if (leg === 'outbound') {
      outboundSeats = updater(outboundSeats);
    } else {
      returnSeats = updater(returnSeats);
    }
  }

  function applySeatPatch(flightIdNum: number, seatIds: Set<number>, status: string) {
    if (outboundFlight?.flight_id === flightIdNum) {
      outboundSeats = outboundSeats.map((s) =>
        seatIds.has(s.flight_seat_id) ? { ...s, status } : s
      );
    }
    if (returnFlight?.flight_id === flightIdNum) {
      returnSeats = returnSeats.map((s) =>
        seatIds.has(s.flight_seat_id) ? { ...s, status } : s
      );
    }
    activeBooking.handleExternalSeatUpdate(flightIdNum, seatIds, status);
  }

  async function syncSeatsFromServer(
    leg: 'outbound' | 'return',
    targetFlightId: number,
    rethrow = false
  ) {
    try {
      const fetched = await flightsApi.getFlightSeats(targetFlightId);
      if (isDestroyed) return;
      const statusBySeatId = new Map<number, string>(
        fetched.map((s) => [s.flight_seat_id, s.status])
      );
      activeBooking.reconcileWithServerSeats(targetFlightId, statusBySeatId);
      if (leg === 'outbound') {
        outboundSeats = fetched;
      } else {
        returnSeats = fetched;
      }
    } catch (e) {
      if (rethrow) throw e;
    }
  }

  function connectSeatStream(leg: 'outbound' | 'return', targetFlightId: number) {
    if (typeof EventSource === 'undefined' || streamSources.has(targetFlightId)) return;

    streamStatusByFlight = { ...streamStatusByFlight, [targetFlightId]: 'connecting' };
    const es = new EventSource(`/api/v1/flights/${targetFlightId}/seats/stream`);

    es.addEventListener('connect', () => {
      if (isDestroyed) return;
      streamStatusByFlight = { ...streamStatusByFlight, [targetFlightId]: 'live' };
      // Re-sync after subscribe confirmation so no change between initial GET and subscribe is missed
      void syncSeatsFromServer(leg, targetFlightId);
    });

    es.addEventListener('seat_update', (ev: MessageEvent) => {
      if (isDestroyed) return;
      try {
        const payload = JSON.parse(ev.data);
        if (
          typeof payload?.flight_id === 'number' &&
          typeof payload?.status === 'string' &&
          Array.isArray(payload?.flight_seat_ids)
        ) {
          const changedIds = new Set<number>(payload.flight_seat_ids.map(Number));
          applySeatPatch(payload.flight_id, changedIds, payload.status);
        }
      } catch {
        // Ignore malformed SSE event payload
      }
    });

    es.onerror = () => {
      if (isDestroyed) return;
      streamStatusByFlight = { ...streamStatusByFlight, [targetFlightId]: 'reconnecting' };
    };

    streamSources.set(targetFlightId, es);
  }

  function handleVisibilityChange() {
    if (typeof document === 'undefined' || document.visibilityState !== 'visible' || isDestroyed) {
      return;
    }
    if (outboundFlight) void syncSeatsFromServer('outbound', outboundFlight.flight_id);
    if (returnFlight) void syncSeatsFromServer('return', returnFlight.flight_id);
  }

  function cleanupRealtime() {
    isDestroyed = true;
    for (const es of streamSources.values()) {
      es.close();
    }
    streamSources.clear();
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    }
  }

  async function initSeatSelection() {
    const q = router.getQueryParams();
    const returnFlightIdParam = q.return_flight_id ? parseInt(q.return_flight_id, 10) : null;

    try {
      // 1. Fetch Outbound Flight & Start Live SSE Stream
      if (initialFlight) {
        outboundFlight = initialFlight;
      } else if (activeBooking.outboundFlight && activeBooking.outboundFlight.flight_id === effectiveFlightId) {
        outboundFlight = activeBooking.outboundFlight;
      } else {
        outboundFlight = await flightsApi.getFlight(effectiveFlightId);
      }
      if (isDestroyed) return;
      activeBooking.setOutboundFlight(outboundFlight);

      connectSeatStream('outbound', effectiveFlightId);
      await syncSeatsFromServer('outbound', effectiveFlightId, true);
      if (isDestroyed) return;

      // 2. Fetch Return Flight if Round-Trip
      const targetReturnId = returnFlightIdParam || activeBooking.returnFlight?.flight_id || null;
      if (targetReturnId) {
        if (activeBooking.returnFlight && activeBooking.returnFlight.flight_id === targetReturnId) {
          returnFlight = activeBooking.returnFlight;
        } else {
          returnFlight = await flightsApi.getFlight(targetReturnId);
        }
        if (isDestroyed) return;
        activeBooking.setReturnFlight(returnFlight);

        connectSeatStream('return', targetReturnId);
        await syncSeatsFromServer('return', targetReturnId, true);
      }
    } catch (e: any) {
      holdError = e.message || 'Failed to load aircraft cabin layout';
    } finally {
      isLoading = false;
    }
  }

  onMount(() => {
    void initSeatSelection();
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', handleVisibilityChange);
    }
    return () => {
      cleanupRealtime();
    };
  });

  onDestroy(() => {
    cleanupRealtime();
  });

  function isUserHeldSeat(seat: FlightSeat): boolean {
    return (
      seat.status === 'HELD' &&
      activeBooking.isHolding &&
      currentLegHeldSeats.some((s) => s.flight_seat_id === seat.flight_seat_id)
    );
  }

  function formatFlightDate(isoString?: string): string {
    if (!isoString) return '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(isoString)) {
      const [y, m, d] = isoString.split('-').map(Number);
      const dt = new Date(Date.UTC(y, m - 1, d));
      return dt.toLocaleDateString('en-US', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        timeZone: 'UTC',
      });
    }
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleDateString('en-US', {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      timeZone: 'UTC',
    });
  }

  function formatFlightTime(isoString?: string): string {
    if (!isoString) return '';
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'UTC',
    });
  }

  async function handleSelectSeat(seat: FlightSeat) {
    if (!currentFlight) return;

    // Hard Authorization: Must be authenticated to select/hold seats
    if (!auth.isAuthenticated) {
      holdError = 'Authentication required. Please sign in to your SkyPal passenger account before holding seats.';
      const returnParam = returnFlight ? `?return_flight_id=${returnFlight.flight_id}` : '';
      const redirectPath = `/flights/${effectiveFlightId}/seats${returnParam}`;
      router.navigate(`/login?redirect=${encodeURIComponent(redirectPath)}`);
      return;
    }

    const isAlreadyHeld = isUserHeldSeat(seat);

    // If occupied/booked by someone else, or held by someone else, ignore
    if (seat.status === 'BOOKED') return;
    if (seat.status === 'HELD' && !isAlreadyHeld) return;

    isHolding = true;
    holdError = null;

    const targetLeg = activeLeg;
    const heldList = targetLeg === 'outbound' ? activeBooking.outboundSeats : activeBooking.returnSeats;
    const token = targetLeg === 'outbound' ? activeBooking.outboundHoldToken : activeBooking.returnHoldToken;

    try {
      if (isAlreadyHeld) {
        // Unselect this seat
        const remainingSeats = heldList.filter((s) => s.flight_seat_id !== seat.flight_seat_id);

        if (remainingSeats.length === 0) {
          // Unselected all seats for this leg -> release hold in Redis
          await activeBooking.releaseLegHold(targetLeg);
        } else {
          // Update hold in Redis with remaining seats
          const res = await flightsApi.holdSeats(currentFlight.flight_id, {
            flight_seat_ids: remainingSeats.map((s) => s.flight_seat_id),
            hold_token: token || undefined,
            hold_duration_seconds: 120,
          });

          activeBooking.setLegHold(
            targetLeg,
            currentFlight,
            remainingSeats,
            res.hold_token,
            res.hold_duration_seconds || 120
          );
        }

        updateLegSeats(targetLeg, (seats) =>
          seats.map((s) => (s.flight_seat_id === seat.flight_seat_id ? { ...s, status: 'AVAILABLE' } : s))
        );
      } else {
        // Add this seat (up to 8 seats per leg)
        if (heldList.length >= 8) {
          holdError = 'Maximum of 8 seats can be selected per flight leg.';
          return;
        }

        const newSeats = [...heldList, seat];
        const res = await flightsApi.holdSeats(currentFlight.flight_id, {
          flight_seat_ids: newSeats.map((s) => s.flight_seat_id),
          hold_token: token || undefined,
          hold_duration_seconds: 120,
        });

        activeBooking.setLegHold(
          targetLeg,
          currentFlight,
          newSeats,
          res.hold_token,
          res.hold_duration_seconds || 120
        );

        updateLegSeats(targetLeg, (seats) =>
          seats.map((s) => (s.flight_seat_id === seat.flight_seat_id ? { ...s, status: 'HELD' } : s))
        );
      }
    } catch (err: any) {
      holdError = err.message || 'Seat selection failed. Please choose an alternate seat.';
      await syncSeatsFromServer(targetLeg, currentFlight.flight_id);
    } finally {
      isHolding = false;
    }
  }

  async function removeSeatFromWidget(leg: 'outbound' | 'return', seat: FlightSeat) {
    const flight = leg === 'outbound' ? outboundFlight : returnFlight;
    if (!flight) return;
    const heldList = leg === 'outbound' ? activeBooking.outboundSeats : activeBooking.returnSeats;
    const token = leg === 'outbound' ? activeBooking.outboundHoldToken : activeBooking.returnHoldToken;
    const remainingSeats = heldList.filter((s) => s.flight_seat_id !== seat.flight_seat_id);

    isHolding = true;
    try {
      if (remainingSeats.length === 0) {
        await activeBooking.releaseLegHold(leg);
      } else {
        const res = await flightsApi.holdSeats(flight.flight_id, {
          flight_seat_ids: remainingSeats.map((s) => s.flight_seat_id),
          hold_token: token || undefined,
          hold_duration_seconds: 120,
        });
        activeBooking.setLegHold(leg, flight, remainingSeats, res.hold_token, 120);
      }

      updateLegSeats(leg, (seats) =>
        seats.map((s) => (s.flight_seat_id === seat.flight_seat_id ? { ...s, status: 'AVAILABLE' } : s))
      );
    } catch (err: any) {
      holdError = err.message || 'Failed to remove seat';
      await syncSeatsFromServer(leg, flight.flight_id);
    } finally {
      isHolding = false;
    }
  }

  async function handleCancelAllHolds() {
    const outIds = new Set(activeBooking.outboundSeats.map((s) => s.flight_seat_id));
    const retIds = new Set(activeBooking.returnSeats.map((s) => s.flight_seat_id));
    await activeBooking.releaseActiveHold();
    outboundSeats = outboundSeats.map((s) =>
      outIds.has(s.flight_seat_id) ? { ...s, status: 'AVAILABLE' } : s
    );
    returnSeats = returnSeats.map((s) =>
      retIds.has(s.flight_seat_id) ? { ...s, status: 'AVAILABLE' } : s
    );
  }

  function formatTime(seconds: number): string {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }
</script>

<div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
  <!-- Top Navigation & Header -->
  <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm">
    <div>
      <a
        href={searchMemory.origin && searchMemory.destination
          ? `/routes?origin=${searchMemory.origin}&destination=${searchMemory.destination}${searchMemory.departureDate ? `&date=${searchMemory.departureDate}` : ''}${searchMemory.tripType === 'roundtrip' ? `&trip_type=roundtrip${searchMemory.returnDate ? `&return_date=${searchMemory.returnDate}` : ''}` : ''}`
          : '/routes'}
        class="text-xs font-mono font-bold uppercase text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 mb-1 inline-block"
      >
        ← Back to Routes & Schedule
      </a>
      <div class="flex flex-wrap items-center gap-3">
        <h1 class="font-sans text-xl sm:text-2xl font-extrabold text-slate-900 dark:text-white">
          Cabin Seat Selection
        </h1>
        {#if isRoundTrip}
          <span class="font-mono text-xs px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 border border-slate-300 dark:border-slate-700 font-bold">
            Round-Trip Journey
          </span>
        {/if}
      </div>
    </div>

    <!-- Active Hold Status Timer Pill -->
    {#if activeBooking.isHolding}
      <div class="bg-amber-500 text-slate-950 px-4 py-2 rounded-xl flex items-center gap-3 shadow-sm self-start sm:self-auto font-mono text-xs font-bold">
        <span>Courtesy Hold (2m):</span>
        <span class="bg-slate-950 text-amber-400 px-2 py-0.5 rounded-md font-mono text-xs">
          {formatTime(activeBooking.secondsRemaining)}
        </span>
      </div>
    {/if}
  </div>

  <!-- Hard Authorization Banner when logged out -->
  {#if !auth.isAuthenticated}
    <div class="bg-amber-50 dark:bg-amber-900 border border-amber-300 dark:border-amber-700 text-amber-900 dark:text-amber-100 rounded-2xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm">
      <div class="flex items-center gap-3.5">
        <span class="text-2xl">🔒</span>
        <div>
          <div class="font-bold text-sm text-slate-900 dark:text-white font-sans">
            Passenger Sign In Required to Reserve Seats
          </div>
          <div class="text-xs text-amber-900 dark:text-amber-200 font-sans mt-0.5 font-medium">
            You must be logged into your SkyPal passenger account before selecting and locking a seat.
          </div>
        </div>
      </div>
      <a
        href={`/login?redirect=${encodeURIComponent(`/flights/${effectiveFlightId}/seats${returnFlight ? `?return_flight_id=${returnFlight.flight_id}` : ''}`)}`}
        class="px-5 py-2.5 bg-sky-600 hover:bg-sky-500 text-white font-bold text-xs uppercase tracking-wider rounded-xl shadow-sm transition-all whitespace-nowrap self-start sm:self-auto inline-flex items-center gap-1.5"
      >
        <span>Sign In / Register</span>
        <span>&rarr;</span>
      </a>
    </div>
  {/if}

  {#if holdError}
    <div class="p-3.5 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
      {holdError}
    </div>
  {/if}

  <!-- Main Multi-Leg Layout: Left Sidebar + Cabin Grid -->
  <div class="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
    <!-- LEFT SIDEBAR: Flight Tabs & Unified Reservation Summary -->
    <div class="lg:col-span-4 space-y-5">
      <!-- Flight Leg Switcher Tabs (For Round-Trip) -->
      {#if isRoundTrip}
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-3.5 shadow-sm space-y-2.5">
          <div class="text-[11px] font-bold uppercase tracking-wider text-slate-400 font-mono px-1">
            Choose Flight Leg to View:
          </div>

          <!-- Tab 1: Outbound Leg -->
          <button
            type="button"
            onclick={() => (activeLeg = 'outbound')}
            class="w-full text-left p-3.5 rounded-xl border transition-all flex flex-col gap-1.5 cursor-pointer {activeLeg === 'outbound' ? 'border-2 border-slate-900 dark:border-slate-300 bg-slate-100 dark:bg-slate-800 shadow-sm' : 'border border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'}"
          >
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold uppercase tracking-wider {activeLeg === 'outbound' ? 'text-sky-600 dark:text-sky-400 font-extrabold' : 'text-slate-500'}">
                1. Outbound Flight
              </span>
              {#if activeBooking.outboundSeats.length > 0}
                <span class="bg-emerald-600 text-white text-[10px] font-mono font-bold px-2 py-0.5 rounded">
                  {activeBooking.outboundSeats.length} {activeBooking.outboundSeats.length === 1 ? 'Seat' : 'Seats'}
                </span>
              {:else}
                <span class="text-amber-500 text-[10px] font-mono font-bold">Seat Needed</span>
              {/if}
            </div>
            <div class="font-bold text-sm text-slate-900 dark:text-white flex items-center justify-between">
              <span>Flight No: {outboundFlight?.flight_number || `FL-${effectiveFlightId}`}</span>
              <span class="text-xs font-mono font-normal text-slate-500">{outboundFlight?.origin} → {outboundFlight?.destination}</span>
            </div>
            {#if outboundFlight?.departure_time}
              <div class="text-[11px] font-mono text-slate-600 dark:text-slate-400 font-medium pt-0.5">
                {formatFlightDate(outboundFlight.departure_time)} &bull; {formatFlightTime(outboundFlight.departure_time)}
              </div>
            {/if}
          </button>

          <!-- Tab 2: Return Leg -->
          <button
            type="button"
            onclick={() => (activeLeg = 'return')}
            class="w-full text-left p-3.5 rounded-xl border transition-all flex flex-col gap-1.5 cursor-pointer {activeLeg === 'return' ? 'border-2 border-slate-900 dark:border-slate-300 bg-slate-100 dark:bg-slate-800 shadow-sm' : 'border border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50'}"
          >
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold uppercase tracking-wider {activeLeg === 'return' ? 'text-sky-600 dark:text-sky-400 font-extrabold' : 'text-slate-500'}">
                2. Return Flight
              </span>
              {#if activeBooking.returnSeats.length > 0}
                <span class="bg-emerald-600 text-white text-[10px] font-mono font-bold px-2 py-0.5 rounded">
                  {activeBooking.returnSeats.length} {activeBooking.returnSeats.length === 1 ? 'Seat' : 'Seats'}
                </span>
              {:else}
                <span class="text-amber-500 text-[10px] font-mono font-bold">Seat Needed</span>
              {/if}
            </div>
            <div class="font-bold text-sm text-slate-900 dark:text-white flex items-center justify-between">
              <span>Flight No: {returnFlight?.flight_number || 'Return Flight'}</span>
              <span class="text-xs font-mono font-normal text-slate-500">{returnFlight?.origin} → {returnFlight?.destination}</span>
            </div>
            {#if returnFlight?.departure_time}
              <div class="text-[11px] font-mono text-slate-600 dark:text-slate-400 font-medium pt-0.5">
                {formatFlightDate(returnFlight.departure_time)} &bull; {formatFlightTime(returnFlight.departure_time)}
              </div>
            {/if}
          </button>
        </div>
      {/if}

      <!-- Unified Reservation Summary & Checkout Action Card -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 sm:p-6 space-y-5 shadow-sm">
        <div class="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-3">
          <h2 class="text-sm font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono">
            Reservation Summary
          </h2>
          {#if activeBooking.selectedSeats.length > 0}
            <button
              type="button"
              onclick={handleCancelAllHolds}
              class="text-[11px] font-mono text-red-500 hover:text-red-700 font-bold uppercase underline cursor-pointer"
            >
              Clear All
            </button>
          {/if}
        </div>

        <!-- Outbound Leg Summary -->
        <div class="space-y-2">
          <div class="flex items-center justify-between text-xs">
            <span class="font-bold text-slate-700 dark:text-slate-300 font-mono">
              Outbound ({outboundFlight?.flight_number || 'FL'})
            </span>
            <span class="text-slate-500 font-mono text-[11px]">
              {outboundFlight?.origin} → {outboundFlight?.destination}
            </span>
          </div>
          {#if outboundFlight?.departure_time}
            <div class="text-[11px] font-mono text-slate-500">
              {formatFlightDate(outboundFlight.departure_time)}
            </div>
          {/if}

          {#if activeBooking.outboundSeats.length === 0}
            <div class="p-3 bg-slate-50 dark:bg-slate-950 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 text-center text-xs text-slate-400 font-mono">
              No seat selected on outbound flight
            </div>
          {:else}
            <div class="space-y-1.5">
              {#each activeBooking.outboundSeats as seat}
                <div class="p-2.5 bg-slate-50 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs font-mono">
                  <div class="flex items-center gap-2">
                    <span class="font-bold bg-amber-500 text-slate-950 px-2 py-0.5 rounded shadow-sm">
                      {seat.seat_number}
                    </span>
                    <span class="text-slate-600 dark:text-slate-400">{seat.cabin_class}</span>
                  </div>
                  <div class="flex items-center gap-2">
                    <span class="font-bold text-slate-900 dark:text-white">
                      ${parseFloat(seat.final_price?.toString() || '185').toFixed(2)}
                    </span>
                    <button
                      type="button"
                      onclick={() => removeSeatFromWidget('outbound', seat)}
                      class="text-slate-400 hover:text-red-500 font-bold text-sm px-1 cursor-pointer"
                      title="Remove seat"
                    >
                      &times;
                    </button>
                  </div>
                </div>
              {/each}
            </div>
          {/if}
        </div>

        <!-- Return Leg Summary (if round trip) -->
        {#if isRoundTrip}
          <div class="space-y-2 pt-2 border-t border-slate-200 dark:border-slate-800">
            <div class="flex items-center justify-between text-xs">
              <span class="font-bold text-slate-700 dark:text-slate-300 font-mono">
                Return ({returnFlight?.flight_number || 'FL'})
              </span>
              <span class="text-slate-500 font-mono text-[11px]">
                {returnFlight?.origin} → {returnFlight?.destination}
              </span>
            </div>
            {#if returnFlight?.departure_time}
              <div class="text-[11px] font-mono text-slate-500">
                {formatFlightDate(returnFlight.departure_time)}
              </div>
            {/if}

            {#if activeBooking.returnSeats.length === 0}
              <div class="p-3 bg-slate-50 dark:bg-slate-950 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 text-center text-xs text-slate-400 font-mono">
                No seat selected on return flight
              </div>
            {:else}
              <div class="space-y-1.5">
                {#each activeBooking.returnSeats as seat}
                  <div class="p-2.5 bg-slate-50 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs font-mono">
                    <div class="flex items-center gap-2">
                      <span class="font-bold bg-amber-500 text-slate-950 px-2 py-0.5 rounded shadow-sm">
                        {seat.seat_number}
                      </span>
                      <span class="text-slate-600 dark:text-slate-400">{seat.cabin_class}</span>
                    </div>
                    <div class="flex items-center gap-2">
                      <span class="font-bold text-slate-900 dark:text-white">
                        ${parseFloat(seat.final_price?.toString() || '185').toFixed(2)}
                      </span>
                      <button
                        type="button"
                        onclick={() => removeSeatFromWidget('return', seat)}
                        class="text-slate-400 hover:text-red-500 font-bold text-sm px-1 cursor-pointer"
                        title="Remove seat"
                      >
                        &times;
                      </button>
                    </div>
                  </div>
                {/each}
              </div>
            {/if}
          </div>
        {/if}

        <!-- Total Fare & Checkout Trigger -->
        <div class="pt-3 border-t border-slate-200 dark:border-slate-800 space-y-3 font-mono">
          <div class="flex items-center justify-between">
            <span class="text-xs uppercase font-bold text-slate-500">Total Combined Fare:</span>
            <span class="text-xl font-bold text-emerald-600 dark:text-emerald-400">
              ${activeBooking.totalHoldPrice.toFixed(2)}
            </span>
          </div>

          <!-- Quick Next Leg Prompt (if round trip and user has chosen outbound but not return) -->
          {#if isRoundTrip && activeLeg === 'outbound' && activeBooking.returnSeats.length === 0 && activeBooking.outboundSeats.length > 0}
            <button
              type="button"
              onclick={() => (activeLeg = 'return')}
              class="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold text-xs uppercase tracking-wider py-3 rounded-xl transition-all shadow-sm flex items-center justify-center gap-2 cursor-pointer"
            >
              <span>Next: Select Return Seat ({returnFlight?.destination || 'Return'})</span>
              <span>&rarr;</span>
            </button>
          {/if}

          <!-- Unified Checkout Button -->
          {#if activeBooking.selectedSeats.length > 0}
            <a
              href="/checkout"
              class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs uppercase tracking-wider py-3.5 rounded-xl transition-all shadow-sm flex items-center justify-center gap-2 cursor-pointer"
            >
              <span>Proceed to Checkout ({activeBooking.selectedSeats.length} {activeBooking.selectedSeats.length === 1 ? 'Seat' : 'Seats'})</span>
              <span>&rarr;</span>
            </a>
          {:else}
            <button
              type="button"
              disabled
              class="w-full bg-emerald-600 text-white font-bold text-xs uppercase tracking-wider py-3.5 rounded-xl transition-all shadow-sm flex items-center justify-center gap-2 opacity-40 cursor-not-allowed"
            >
              <span>Proceed to Checkout (0 Seats)</span>
              <span>&rarr;</span>
            </button>
          {/if}
        </div>
      </div>
    </div>

    <!-- RIGHT COLUMN: Interactive Aircraft Cabin Map -->
    <div class="lg:col-span-8 space-y-4">
      <!-- Current Flight Details Header -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-sm">
        <div>
          <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 font-mono block">
            {activeLeg === 'outbound' ? 'Outbound Cabin Map' : 'Return Cabin Map'}
          </span>
          <div class="flex flex-wrap items-center gap-3 mt-1">
            <h2 class="text-xl font-extrabold text-slate-900 dark:text-white font-sans">
              Flight No: {currentFlight?.flight_number || 'Loading...'}
            </h2>
            {#if currentFlight}
              <span class="font-mono text-xs px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-300 dark:border-slate-700 font-bold">
                {currentFlight.origin} → {currentFlight.destination}
              </span>
              <span class="font-mono text-xs text-slate-600 dark:text-slate-300 font-semibold">
                {formatFlightDate(currentFlight.departure_time)} &bull; {formatFlightTime(currentFlight.departure_time)}
              </span>
            {/if}
          </div>
        </div>

        <div class="text-xs font-mono text-slate-500 text-left sm:text-right">
          <div>Scheduled Non-Stop Service</div>
          <div class="text-[11px] text-slate-400">Click any available seat to reserve</div>
        </div>
      </div>

      <!-- Aircraft Cabin Map Legend -->
      <div class="flex flex-wrap items-center justify-between gap-4 py-2 border-b border-slate-200 dark:border-slate-800 text-xs font-semibold uppercase tracking-wider font-mono">
        <div class="flex items-center gap-5">
          <div class="flex items-center gap-2">
            <span class="w-4 h-4 bg-emerald-600 rounded-sm inline-block"></span>
            <span class="text-slate-700 dark:text-slate-300">Available</span>
          </div>
          <div class="flex items-center gap-2">
            <span class="w-4 h-4 bg-amber-500 rounded-sm inline-block"></span>
            <span class="text-slate-700 dark:text-slate-300">Selected (2m Hold)</span>
          </div>
          <div class="flex items-center gap-2">
            <span class="w-4 h-4 bg-slate-300 dark:bg-slate-700 rounded-sm inline-block"></span>
            <span class="text-slate-400">Occupied / Reserved</span>
          </div>
        </div>
        <div class="text-slate-500 text-[11px] flex items-center gap-2">
          <span
            class="w-2 h-2 rounded-full inline-block {currentStreamStatus === 'live' ? 'bg-emerald-500' : 'bg-amber-500'}"
          ></span>
          <span>
            {currentStreamStatus === 'live'
              ? 'Live Redis Inventory'
              : currentStreamStatus === 'reconnecting'
                ? 'Reconnecting Live Stream...'
                : 'Connecting Live Stream...'}
          </span>
        </div>
      </div>

      <!-- Cabin Layout Grid -->
      {#if isLoading}
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-12 text-center font-mono text-sm text-slate-500">
          Loading aircraft seating plan...
        </div>
      {:else}
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 max-w-xl mx-auto shadow-sm">
          <div class="text-center font-mono text-xs uppercase font-bold text-slate-400 mb-6 pb-2 border-b border-slate-200 dark:border-slate-800">
            Aircraft Nose / Cockpit
          </div>

          <!-- Seats Grid: 6 columns with an aisle between 3 and 4 -->
          <div class="grid grid-cols-6 gap-2">
            {#each currentSeats as seat, idx}
              {@const isHeldByMe = isUserHeldSeat(seat)}
              <button
                type="button"
                disabled={(!isHeldByMe && seat.status !== 'AVAILABLE') || isHolding}
                onclick={() => handleSelectSeat(seat)}
                class="h-10 rounded-lg text-xs font-mono font-bold transition-all relative flex flex-col items-center justify-center
                  {seat.status === 'AVAILABLE' ? 'bg-emerald-600 hover:bg-emerald-500 text-white cursor-pointer active:translate-y-[1px]' : ''}
                  {isHeldByMe ? 'bg-amber-500 text-slate-950 font-black border-2 border-slate-950 ring-2 ring-amber-400 cursor-pointer shadow-sm' : ''}
                  {!isHeldByMe && seat.status === 'HELD' ? 'bg-slate-300 dark:bg-slate-700 text-slate-500 dark:text-slate-400 font-bold cursor-not-allowed border border-slate-400' : ''}
                  {seat.status === 'BOOKED' ? 'bg-slate-200 dark:bg-slate-800 text-slate-400 dark:text-slate-600 cursor-not-allowed' : ''}
                  {idx % 6 === 2 ? 'mr-3' : ''}
                "
                title={!auth.isAuthenticated ? 'Sign In required to select seat' : isHeldByMe ? `Seat ${seat.seat_number} - Selected by You (Click to Unselect)` : seat.status !== 'AVAILABLE' ? `Seat ${seat.seat_number} - Occupied / Reserved` : `Seat ${seat.seat_number} - ${seat.cabin_class} ($${seat.final_price})`}
              >
                <span>{seat.seat_number}</span>
              </button>
            {/each}
          </div>

          <div class="text-center font-mono text-xs uppercase font-bold text-slate-400 mt-6 pt-2 border-t border-slate-200 dark:border-slate-800">
            Aircraft Tail / Galley
          </div>
        </div>
      {/if}
    </div>
  </div>
</div>
