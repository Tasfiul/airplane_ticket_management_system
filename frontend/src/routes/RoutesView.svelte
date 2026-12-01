<script lang="ts">
  import { onMount } from 'svelte';
  import { flightsApi } from '../lib/api/flights';
  import type { Airport, Flight } from '../lib/types/flight';
  import { router } from '../lib/router/router.svelte';
  import { searchMemory } from '../lib/state/searchMemory.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import AirportSearchInput from '../lib/components/common/AirportSearchInput.svelte';

  let airports = $state<Airport[]>([]);

  let origin = $state('');
  let destination = $state('');
  const todayStr = new Date().toISOString().split('T')[0];
  let departureDate = $state('');
  let returnDate = $state('');
  let tripType = $state<'oneway' | 'roundtrip'>('oneway');

  // Flights for Outbound and Connected Return legs (Starts with NO automatic pre-selection!)
  let outboundFlights = $state<Flight[]>([]);
  let returnFlights = $state<Flight[]>([]);
  let selectedOutbound = $state<Flight | null>(null);
  let selectedReturn = $state<Flight | null>(null);
  let activeLeg = $state<'outbound' | 'return'>('outbound');

  let isLoading = $state(false);
  let errorMsg = $state<string | null>(null);
  let outboundDateNote = $state<string | null>(null);
  let returnDateNote = $state<string | null>(null);
  let hasLoaded = $state(false);
  let sortBy = $state<'price' | 'time' | 'seats'>('price');
  let lastSyncedSearch = $state<string | null>(null);

  function syncFromUrl(searchStr: string) {
    lastSyncedSearch = searchStr;
    const params = new URLSearchParams(searchStr);
    origin = (params.get('origin') || '').toUpperCase();
    destination = (params.get('destination') || '').toUpperCase();
    departureDate = params.get('date') || '';
    returnDate = params.get('return_date') || '';
    tripType = params.get('trip_type') === 'roundtrip' ? 'roundtrip' : 'oneway';

    if (origin && destination) {
      fetchFlights();
    } else {
      outboundFlights = [];
      returnFlights = [];
      selectedOutbound = null;
      selectedReturn = null;
      activeLeg = 'outbound';
      outboundDateNote = null;
      returnDateNote = null;
      errorMsg = null;
      hasLoaded = false;
    }
  }

  onMount(async () => {
    try {
      airports = await flightsApi.getAirports().catch(() => []);
    } catch (e: any) {
      errorMsg = e.message || 'Failed to initialize routes';
    }
  });

  $effect(() => {
    const currentSearch = router.currentSearch;
    if (currentSearch !== lastSyncedSearch) {
      syncFromUrl(currentSearch);
    }
  });

  function flightDateKey(isoString: string): string {
    if (!isoString) return '';
    return isoString.slice(0, 10);
  }

  async function fetchFlights(showEmptyValidation = false) {
    const orig = origin.trim().toUpperCase();
    const dest = destination.trim().toUpperCase();

    if (!orig || !dest) {
      outboundFlights = [];
      returnFlights = [];
      selectedOutbound = null;
      selectedReturn = null;
      outboundDateNote = null;
      returnDateNote = null;
      errorMsg = showEmptyValidation
        ? 'Please specify both departure origin and arrival destination.'
        : null;
      hasLoaded = false;
      return;
    }

    if (orig === dest) {
      errorMsg = 'Origin and Destination must be different airports.';
      outboundFlights = [];
      returnFlights = [];
      return;
    }

    if (tripType === 'roundtrip' && returnDate && departureDate && returnDate < departureDate) {
      errorMsg = 'Return date must be on or after the departure date.';
      outboundFlights = [];
      returnFlights = [];
      selectedOutbound = null;
      selectedReturn = null;
      outboundDateNote = null;
      returnDateNote = null;
      hasLoaded = false;
      return;
    }

    // Clear stale leg selections if route or selected dates changed
    if (
      selectedOutbound &&
      (selectedOutbound.origin !== orig ||
        selectedOutbound.destination !== dest ||
        (departureDate && flightDateKey(selectedOutbound.departure_time) !== departureDate))
    ) {
      selectedOutbound = null;
    }
    if (
      selectedReturn &&
      (selectedReturn.origin !== dest ||
        selectedReturn.destination !== orig ||
        (returnDate && flightDateKey(selectedReturn.departure_time) !== returnDate))
    ) {
      selectedReturn = null;
    }

    isLoading = true;
    errorMsg = null;
    outboundDateNote = null;
    returnDateNote = null;
    hasLoaded = true;

    // Update search memory and URL query string in-place
    searchMemory.setSearch({
      origin: orig,
      destination: dest,
      departureDate,
      returnDate: tripType === 'roundtrip' ? returnDate : '',
      tripType,
    });

    let queryStr = `?origin=${orig}&destination=${dest}`;
    if (departureDate) queryStr += `&date=${departureDate}`;
    if (tripType === 'roundtrip') {
      queryStr += `&trip_type=roundtrip`;
      if (returnDate) queryStr += `&return_date=${returnDate}`;
    }
    lastSyncedSearch = queryStr;
    router.navigate(`/routes${queryStr}`, true);

    try {
      // 1. Fetch Outbound Leg (Origin -> Destination) strictly matching departureDate if provided
      const outRes = await flightsApi.searchFlights({
        origin: orig,
        destination: dest,
        departure_date: departureDate || undefined,
        page: 1,
        page_size: 25,
      });

      outboundFlights = outRes.items || [];
      if (outboundFlights.length === 0 && departureDate) {
        outboundDateNote = `No outbound flights scheduled on ${formatFlightDate(departureDate)} for ${orig} → ${dest}.`;
      }

      // 2. If Round Trip: Fetch Return Leg (Destination -> Origin) strictly matching returnDate if provided
      if (tripType === 'roundtrip') {
        const retRes = await flightsApi.searchFlights({
          origin: dest,
          destination: orig,
          departure_date: returnDate || undefined,
          min_departure_date: !returnDate && departureDate ? departureDate : undefined,
          page: 1,
          page_size: 25,
        });

        let retItems = retRes.items || [];
        if (!returnDate && departureDate) {
          retItems = retItems.filter((f) => flightDateKey(f.departure_time) >= departureDate);
        }
        returnFlights = retItems.slice(0, 25);

        if (returnFlights.length === 0 && returnDate) {
          returnDateNote = `No return flights scheduled on ${formatFlightDate(returnDate)} for ${dest} → ${orig}.`;
        }
      } else {
        returnFlights = [];
        selectedReturn = null;
      }
    } catch (err: any) {
      errorMsg = err.message || 'Failed to query flight schedules';
    } finally {
      isLoading = false;
    }
  }

  function swapAirports() {
    const temp = origin;
    origin = destination;
    destination = temp;
    fetchFlights();
  }

  function formatFlightDate(isoString: string): string {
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
    if (isNaN(d.getTime())) return isoString;
    return d.toLocaleDateString('en-US', {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      timeZone: 'UTC',
    });
  }

  function formatFlightTime(isoString: string): string {
    if (!isoString) return '';
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'UTC',
    });
  }

  function calculateDuration(depStr: string, arrStr: string): string {
    const dep = new Date(depStr).getTime();
    const arr = new Date(arrStr).getTime();
    if (isNaN(dep) || isNaN(arr)) return '2h · Non-stop';
    const diffMins = Math.max(60, Math.round((arr - dep) / (1000 * 60)));
    const hours = Math.floor(diffMins / 60);
    const mins = diffMins % 60;
    return `${hours}h ${mins > 0 ? `${mins}m` : ''} · Non-stop`;
  }

  // Active leg flights sorted reactively
  let displayedFlights = $derived.by(() => {
    const list = [...(activeLeg === 'outbound' || tripType === 'oneway' ? outboundFlights : returnFlights)];
    if (sortBy === 'price') {
      return list.sort((a, b) => parseFloat(a.base_price.toString()) - parseFloat(b.base_price.toString()));
    } else if (sortBy === 'time') {
      return list.sort((a, b) => new Date(a.departure_time).getTime() - new Date(b.departure_time).getTime());
    } else if (sortBy === 'seats') {
      return list.sort((a, b) => (b.available_seats_count ?? 0) - (a.available_seats_count ?? 0));
    }
    return list;
  });

  function selectFlightForLeg(flight: Flight) {
    if (activeLeg === 'outbound') {
      selectedOutbound = flight;
      if (tripType === 'roundtrip' && !selectedReturn) {
        activeLeg = 'return';
      }
    } else {
      selectedReturn = flight;
    }
  }

  function unselectFlightForLeg(leg: 'outbound' | 'return') {
    if (leg === 'outbound') {
      selectedOutbound = null;
    } else {
      selectedReturn = null;
    }
  }

  let totalRoundTripFare = $derived.by(() => {
    if (!selectedOutbound || !selectedReturn) return '0.00';
    return (parseFloat(selectedOutbound.base_price.toString()) + parseFloat(selectedReturn.base_price.toString())).toFixed(2);
  });
</script>

<div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
  <!-- Section 1: Route & Date Search Console -->
  <section class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 sm:p-8 shadow-sm transition-colors">
    <div class="border-b border-slate-200 dark:border-slate-800 pb-5 mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div class="space-y-1">
        <h1 class="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white font-sans flex items-center gap-3">
          <span class="w-2.5 h-7 bg-sky-600 rounded-full"></span>
          <span>Flight Schedules & Search</span>
        </h1>
        <p class="text-sm text-slate-500 dark:text-slate-400">
          Search commercial departures, select connected round-trip itineraries, and hold cabin seats in real-time.
        </p>
      </div>

      <!-- Trip Type Selector -->
      <div class="flex items-center gap-1.5 self-start sm:self-auto bg-slate-100 dark:bg-slate-800 p-1.5 rounded-xl border border-slate-300 dark:border-slate-700">
        <button
          type="button"
          onclick={() => { tripType = 'oneway'; activeLeg = 'outbound'; fetchFlights(); }}
          class="px-4 py-2 text-xs font-bold uppercase rounded-lg transition-all cursor-pointer {tripType === 'oneway' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-200 dark:hover:bg-slate-700'}"
        >
          One Way
        </button>
        <button
          type="button"
          onclick={() => { tripType = 'roundtrip'; fetchFlights(); }}
          class="px-4 py-2 text-xs font-bold uppercase rounded-lg transition-all cursor-pointer {tripType === 'roundtrip' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-200 dark:hover:bg-slate-700'}"
        >
          Round Trip
        </button>
      </div>
    </div>

    <!-- Typeable Origin & Destination Form with Quick Swap & Dates -->
    <form onsubmit={(e) => { e.preventDefault(); fetchFlights(true); }} class="space-y-4">
      <div class="grid grid-cols-1 md:grid-cols-12 gap-4 items-end">
        <!-- Typeable Departure Origin -->
        <div class="md:col-span-5">
          <AirportSearchInput
            id="routes-search-origin"
            label="Departure Origin"
            bind:value={origin}
            {airports}
            onchange={fetchFlights}
            placeholder="e.g. JFK or New York"
          />
        </div>

        <!-- Swap Button -->
        <div class="md:col-span-2 flex items-center justify-center">
          <button
            type="button"
            onclick={swapAirports}
            title="Swap Airports"
            class="w-11 h-11 rounded-full border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:text-sky-600 dark:hover:text-sky-400 hover:border-sky-500 hover:rotate-180 transition-all duration-300 flex items-center justify-center shadow-sm mb-0.5 cursor-pointer"
          >
            <span class="text-lg font-bold">⇄</span>
          </button>
        </div>

        <!-- Typeable Arrival Destination -->
        <div class="md:col-span-5">
          <AirportSearchInput
            id="routes-search-dest"
            label="Arrival Destination"
            bind:value={destination}
            {airports}
            onchange={fetchFlights}
            placeholder="e.g. LAX or Los Angeles"
          />
        </div>
      </div>

      <!-- Date Row & Submit (Compact, Right-Sized Date Slots) -->
      <div class="flex flex-col sm:flex-row items-end justify-between gap-4 pt-1">
        <div class="flex flex-col sm:flex-row items-end gap-4 w-full sm:w-auto">
          <!-- Departure Date (Compact Width) -->
          <div class="w-full sm:w-56">
            <label for="routes-dep-date" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1.5 font-sans">
              Departure Date {tripType === 'roundtrip' ? '(Outbound)' : ''}
            </label>
            <input
              id="routes-dep-date"
              type="date"
              bind:value={departureDate}
              onchange={() => fetchFlights()}
              min={todayStr}
              class="w-full bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-4 py-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans shadow-sm"
            />
          </div>

          <!-- Return Date (Only visible for roundtrip) -->
          {#if tripType === 'roundtrip'}
            <div class="w-full sm:w-56">
              <label for="routes-ret-date" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1.5 font-sans">
                Return Date (Inbound)
              </label>
              <input
                id="routes-ret-date"
                type="date"
                bind:value={returnDate}
                onchange={() => fetchFlights()}
                min={departureDate || todayStr}
                class="w-full bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-4 py-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans shadow-sm"
              />
            </div>
          {/if}
        </div>

        <div class="w-full sm:w-56">
          <button
            type="submit"
            disabled={isLoading}
            class="w-full bg-sky-600 hover:bg-sky-500 active:scale-[0.99] text-white font-bold uppercase tracking-wider py-4 px-6 rounded-xl text-xs transition-all shadow-sm disabled:opacity-50 cursor-pointer"
          >
            {isLoading ? 'Updating Schedules...' : 'Search Schedules'}
          </button>
        </div>
      </div>
    </form>

    {#if errorMsg}
      <div class="mt-4 p-3.5 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
        {errorMsg}
      </div>
    {/if}
  </section>

  <!-- Section Separation Line -->
  <div class="relative py-2">
    <div class="border-t-2 border-slate-200 dark:border-slate-800"></div>
  </div>

  <!-- Section 2: Connected Round-Trip Itinerary Builder (Only when Round-Trip selected) -->
  {#if tripType === 'roundtrip'}
    <section class="space-y-4">
      <div class="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2">
        <div class="flex items-center gap-2">
          <span class="w-2.5 h-6 bg-emerald-600 rounded-full"></span>
          <h2 class="text-lg sm:text-xl font-bold uppercase tracking-tight text-slate-900 dark:text-white font-mono">
            Round-Trip Itinerary Builder
          </h2>
        </div>
        <span class="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 font-mono">
          Select Both Legs &bull; Instant Fare Lock
        </span>
      </div>

      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm flex flex-col sm:flex-row items-center justify-between gap-4">
        <div class="flex flex-wrap items-center gap-3 w-full sm:w-auto">
          <!-- Outbound Leg Tab -->
          <button
            type="button"
            onclick={() => (activeLeg = 'outbound')}
            class="flex-1 sm:flex-initial px-4 py-2.5 rounded-xl font-bold text-xs flex items-center justify-center gap-2 transition-all cursor-pointer {activeLeg === 'outbound' ? 'bg-sky-600 text-white shadow-sm' : 'bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300'}"
          >
            <span>1. Outbound ({origin} &rarr; {destination})</span>
            {#if selectedOutbound}
              <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-mono">
                <span>✓ {selectedOutbound.flight_number} ({formatFlightDate(selectedOutbound.departure_time)})</span>
                <span
                  role="button"
                  tabindex="0"
                  onclick={(e) => { e.stopPropagation(); unselectFlightForLeg('outbound'); }}
                  onkeydown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); unselectFlightForLeg('outbound'); } }}
                  class="hover:text-red-200 ml-1 cursor-pointer font-bold"
                  title="Cancel outbound selection"
                >✕</span>
              </span>
            {/if}
          </button>

          <!-- Return Leg Tab -->
          <button
            type="button"
            onclick={() => (activeLeg = 'return')}
            class="flex-1 sm:flex-initial px-4 py-2.5 rounded-xl font-bold text-xs flex items-center justify-center gap-2 transition-all cursor-pointer {activeLeg === 'return' ? 'bg-sky-600 text-white shadow-sm' : 'bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300'}"
          >
            <span>2. Return ({destination} &rarr; {origin})</span>
            {#if selectedReturn}
              <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-mono">
                <span>✓ {selectedReturn.flight_number} ({formatFlightDate(selectedReturn.departure_time)})</span>
                <span
                  role="button"
                  tabindex="0"
                  onclick={(e) => { e.stopPropagation(); unselectFlightForLeg('return'); }}
                  onkeydown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); unselectFlightForLeg('return'); } }}
                  class="hover:text-red-200 ml-1 cursor-pointer font-bold"
                  title="Cancel return selection"
                >✕</span>
              </span>
            {/if}
          </button>
        </div>

        <!-- Live Itinerary Summary Widget -->
        {#if selectedOutbound && selectedReturn}
          <div class="flex items-center justify-between sm:justify-end gap-5 w-full sm:w-auto border-t sm:border-t-0 pt-3 sm:pt-0 border-slate-200 dark:border-slate-800">
            <div class="text-left sm:text-right">
              <span class="text-[10px] uppercase font-bold text-slate-500 dark:text-slate-400 block font-mono">Combined Round-Trip Fare</span>
              <span class="text-xl font-bold font-mono text-slate-900 dark:text-white">
                ${totalRoundTripFare}
              </span>
            </div>

            <a
              href={auth.isAuthenticated
                ? `/flights/${selectedOutbound.flight_id}/seats?return_flight_id=${selectedReturn.flight_id}`
                : `/login?redirect=${encodeURIComponent(`/flights/${selectedOutbound.flight_id}/seats?return_flight_id=${selectedReturn.flight_id}`)}`}
              class="px-5 py-2.5 bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs uppercase tracking-wider rounded-xl shadow-sm transition-all active:scale-[0.98] inline-flex items-center gap-1.5"
            >
              <span>{auth.isAuthenticated ? 'Proceed to Seats' : 'Sign In to Proceed'}</span>
              <span>&rarr;</span>
            </a>
          </div>
        {/if}
      </div>
    </section>

    <!-- Section Separation Line -->
    <div class="relative py-2">
      <div class="border-t-2 border-slate-200 dark:border-slate-800"></div>
    </div>
  {/if}

  <!-- Section 3: Scheduled Flights & Seat Availability -->
  <section class="space-y-6">
    <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b-2 border-slate-200 dark:border-slate-800 pb-4">
      <div class="flex items-start gap-3">
        <span class="w-2.5 h-8 bg-blue-600 rounded-full mt-0.5"></span>
        <div>
          <h2 class="text-2xl sm:text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white font-sans flex flex-wrap items-center gap-3">
            {#if !origin || !destination}
              <span>Scheduled Departures</span>
            {:else if tripType === 'roundtrip'}
              <span>{activeLeg === 'outbound' ? `Outbound Flights: ${origin} → ${destination}` : `Return Flights: ${destination} → ${origin}`}</span>
            {:else}
              <span>Available Departures: {origin} &rarr; {destination}</span>
            {/if}
            <span class="text-xs font-mono font-bold px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 border border-slate-300 dark:border-slate-700">
              {displayedFlights.length} Flights Available
            </span>
            {#if isLoading}
              <span class="text-xs text-sky-600 dark:text-sky-400 font-semibold animate-pulse flex items-center gap-1.5 font-sans">
                <span class="w-2 h-2 rounded-full bg-sky-500 animate-ping"></span>
                <span>Updating schedules...</span>
              </span>
            {/if}
          </h2>
          <p class="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1 font-sans">
            {#if !origin || !destination}
              Select a departure origin and arrival destination above to view live schedules
            {:else}
              {tripType === 'roundtrip' && activeLeg === 'return' ? `Inbound departures on ${formatFlightDate(returnDate) || 'all upcoming dates'}` : `Outbound departures on ${formatFlightDate(departureDate) || 'all upcoming dates'}`} &bull; Non-stop scheduled service with live seat selection
            {/if}
          </p>
        </div>
      </div>

      <!-- Snappy Sort Controls -->
      <div class="flex items-center gap-2 text-xs font-medium self-start lg:self-auto bg-slate-100 dark:bg-slate-800 p-1.5 rounded-xl border border-slate-300 dark:border-slate-700">
        <span class="text-slate-500 dark:text-slate-400 uppercase text-[11px] font-bold px-2">Sort:</span>
        <button
          type="button"
          onclick={() => (sortBy = 'price')}
          class="px-3 py-1.5 rounded-lg border font-semibold transition-all cursor-pointer {sortBy === 'price' ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900 border-slate-900 dark:border-white shadow-sm' : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-slate-500'}"
        >
          Lowest Price
        </button>
        <button
          type="button"
          onclick={() => (sortBy = 'time')}
          class="px-3 py-1.5 rounded-lg border font-semibold transition-all cursor-pointer {sortBy === 'time' ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900 border-slate-900 dark:border-white shadow-sm' : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-slate-500'}"
        >
          Earliest Flight
        </button>
        <button
          type="button"
          onclick={() => (sortBy = 'seats')}
          class="px-3 py-1.5 rounded-lg border font-semibold transition-all cursor-pointer {sortBy === 'seats' ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900 border-slate-900 dark:border-white shadow-sm' : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-slate-500'}"
        >
          Available Seats
        </button>
      </div>
    </div>

    <!-- Schedule Availability Notice -->
    {#if (activeLeg === 'outbound' || tripType === 'oneway') && outboundDateNote}
      <div class="p-4 sm:p-5 rounded-2xl bg-amber-50 dark:bg-amber-900 border border-amber-300 dark:border-amber-700 text-amber-900 dark:text-amber-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3.5 shadow-sm">
        <div class="flex items-start gap-3">
          <span class="text-xl leading-none mt-0.5">⚠️</span>
          <div class="space-y-1">
            <div class="font-bold text-sm sm:text-base font-sans">No Outbound Departures on Selected Date</div>
            <p class="text-xs sm:text-sm leading-relaxed text-amber-900 dark:text-amber-100 font-medium font-sans">
              {outboundDateNote}
            </p>
          </div>
        </div>
        <button
          type="button"
          onclick={() => { departureDate = ''; fetchFlights(); }}
          class="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold uppercase tracking-wider whitespace-nowrap cursor-pointer shadow-sm"
        >
          Show All Upcoming Dates
        </button>
      </div>
    {:else if tripType === 'roundtrip' && activeLeg === 'return' && returnDateNote}
      <div class="p-4 sm:p-5 rounded-2xl bg-amber-50 dark:bg-amber-900 border border-amber-300 dark:border-amber-700 text-amber-900 dark:text-amber-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3.5 shadow-sm">
        <div class="flex items-start gap-3">
          <span class="text-xl leading-none mt-0.5">⚠️</span>
          <div class="space-y-1">
            <div class="font-bold text-sm sm:text-base font-sans">No Return Departures on Selected Date</div>
            <p class="text-xs sm:text-sm leading-relaxed text-amber-900 dark:text-amber-100 font-medium font-sans">
              {returnDateNote}
            </p>
          </div>
        </div>
        <button
          type="button"
          onclick={() => { returnDate = ''; fetchFlights(); }}
          class="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold uppercase tracking-wider whitespace-nowrap cursor-pointer shadow-sm"
        >
          Show All Upcoming Return Dates
        </button>
      </div>
    {/if}

    <!-- Active Results Container -->
    <div class="relative min-h-[160px]">
      {#if isLoading}
        <div class="absolute -top-3 left-0 right-0 h-1 bg-slate-200 dark:bg-slate-800 overflow-hidden rounded-full z-20">
          <div class="h-full bg-sky-500 animate-[pulse_1s_infinite] w-full"></div>
        </div>
      {/if}

      {#if !hasLoaded && !isLoading}
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-10 text-center space-y-2">
          <p class="text-base font-semibold text-slate-700 dark:text-slate-300 font-sans">
            Enter your departure origin and arrival destination above to view flight schedules.
          </p>
          <p class="text-xs text-slate-500 font-sans">
            You can also choose a specific departure or return date to filter matching flights.
          </p>
        </div>
      {:else if displayedFlights.length === 0 && !isLoading && hasLoaded}
        {#if !((activeLeg === 'outbound' || tripType === 'oneway') ? outboundDateNote : returnDateNote)}
          <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-10 text-center space-y-2">
            <p class="text-base font-semibold text-slate-700 dark:text-slate-300 font-sans">
              No scheduled flights found for this route leg and date.
            </p>
            <p class="text-xs text-slate-500 font-sans">
              Try picking another departure or return date, or clear the date filter to view all upcoming scheduled flights.
            </p>
          </div>
        {/if}
      {:else}
        <!-- List with Solid, Industrial Visual Weight -->
        <div class="space-y-3.5 transition-opacity duration-200 {isLoading ? 'opacity-60 pointer-events-none' : 'opacity-100'}">
          {#each displayedFlights as f (f.flight_id)}
            {@const isSelectedLegFlight = (tripType === 'roundtrip' && activeLeg === 'outbound' && selectedOutbound?.flight_id === f.flight_id) || (tripType === 'roundtrip' && activeLeg === 'return' && selectedReturn?.flight_id === f.flight_id)}
            <div class="bg-white dark:bg-slate-900 rounded-2xl p-5 sm:p-6 shadow-sm transition-all duration-150 flex flex-col md:flex-row md:items-center justify-between gap-6 {isSelectedLegFlight ? 'border-2 border-slate-900 dark:border-slate-300 bg-slate-50 dark:bg-slate-800' : 'border border-slate-200 dark:border-slate-800 hover:border-slate-400 dark:hover:border-slate-600'}">
              <!-- Flight Header & Times -->
              <div class="space-y-4 flex-1">
                <div class="flex flex-wrap items-center gap-2.5">
                  <!-- Flight No Badge (No Logo, Pure Clean Typography) -->
                  <span class="inline-flex items-center px-2.5 py-1 bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white rounded-md font-mono text-xs font-bold border border-slate-300 dark:border-slate-700">
                    Flight No: {f.flight_number}
                  </span>

                  <!-- Status Badge -->
                  <span class="text-xs font-mono font-bold uppercase px-2.5 py-0.5 rounded-md {f.status === 'SCHEDULED' ? 'bg-emerald-700 text-white' : 'bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-300'}">
                    {f.status}
                  </span>

                  <!-- Available Seats Badge -->
                  <span class="text-xs font-mono font-bold px-2.5 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 border border-slate-300 dark:border-slate-700">
                    {f.available_seats_count ?? 184} Seats Free
                  </span>

                  {#if (f.available_seats_count ?? 184) <= 25}
                    <span class="text-xs font-mono font-bold px-2 py-0.5 rounded-md bg-amber-500 text-slate-950">
                      Limited Seats
                    </span>
                  {/if}

                  {#if isSelectedLegFlight}
                    <span class="text-xs font-mono font-bold px-2.5 py-0.5 rounded-md bg-emerald-600 text-white">
                      Selected {activeLeg === 'outbound' ? 'Outbound' : 'Return'}
                    </span>
                  {/if}
                </div>

                <!-- Departure & Arrival with Dates and Times -->
                <div class="flex flex-col sm:flex-row sm:items-center gap-6 sm:gap-8 font-mono text-sm sm:text-base font-bold text-slate-800 dark:text-slate-200">
                  <div class="space-y-0.5 min-w-[150px]">
                    <span class="text-[11px] text-slate-500 dark:text-slate-400 block font-bold uppercase tracking-wider font-sans">Departure</span>
                    <div class="text-xs font-mono font-semibold text-slate-700 dark:text-slate-300">
                      {formatFlightDate(f.departure_time)}
                    </div>
                    <div class="text-xl font-mono font-black text-slate-900 dark:text-white">
                      {formatFlightTime(f.departure_time)}
                    </div>
                    <div class="text-xs text-slate-600 dark:text-slate-400 font-bold font-sans">
                      {f.origin} &bull; {f.departure_airport || f.origin}
                    </div>
                  </div>

                  <div class="flex flex-col items-center justify-center flex-1 max-w-[160px] text-center my-2 sm:my-0">
                    <span class="text-[11px] font-sans font-medium text-slate-500 dark:text-slate-400">
                      {calculateDuration(f.departure_time, f.arrival_time)}
                    </span>
                    <div class="w-full flex items-center gap-1 my-1">
                      <span class="w-2 h-2 rounded-full border border-slate-400 bg-slate-400 dark:border-slate-500 dark:bg-slate-500"></span>
                      <span class="flex-1 border-t-2 border-dashed border-slate-300 dark:border-slate-700"></span>
                      <span class="text-slate-500 text-xs">✈</span>
                      <span class="flex-1 border-t-2 border-dashed border-slate-300 dark:border-slate-700"></span>
                      <span class="w-2 h-2 rounded-full border border-slate-400 bg-white dark:bg-slate-900"></span>
                    </div>
                    <span class="text-[10px] font-sans text-slate-400 uppercase tracking-wider">Non-stop</span>
                  </div>

                  <div class="space-y-0.5 min-w-[150px]">
                    <span class="text-[11px] text-slate-500 dark:text-slate-400 block font-bold uppercase tracking-wider font-sans">Arrival</span>
                    <div class="text-xs font-mono font-semibold text-slate-700 dark:text-slate-300">
                      {formatFlightDate(f.arrival_time)}
                    </div>
                    <div class="text-xl font-mono font-black text-slate-900 dark:text-white">
                      {formatFlightTime(f.arrival_time)}
                    </div>
                    <div class="text-xs text-slate-600 dark:text-slate-400 font-bold font-sans">
                      {f.destination} &bull; {f.arrival_airport || f.destination}
                    </div>
                  </div>
                </div>
              </div>

              <!-- Price & Action Link / Selection -->
              <div class="flex items-center justify-between md:justify-end gap-6 pt-4 md:pt-0 border-t md:border-t-0 border-slate-200 dark:border-slate-800">
                <div class="text-left md:text-right">
                  <div class="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold tracking-wide font-sans">
                    {tripType === 'roundtrip' ? 'Flight Fare' : 'Standard Fare'}
                  </div>
                  <div class="font-mono text-2xl font-extrabold text-slate-900 dark:text-white">
                    ${parseFloat(f.base_price.toString()).toFixed(2)}
                  </div>
                  <div class="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium font-sans">Taxes & Fees Included</div>
                </div>

                {#if tripType === 'roundtrip'}
                  {#if isSelectedLegFlight}
                    <div class="flex items-center gap-2">
                      <div class="font-bold uppercase text-xs px-5 py-3.5 rounded-xl bg-emerald-600 text-white shadow-sm inline-flex items-center gap-1.5 cursor-default font-mono">
                        <span>✓ Selected</span>
                      </div>
                      <button
                        type="button"
                        onclick={() => unselectFlightForLeg(activeLeg)}
                        class="font-bold uppercase text-xs px-4 py-3.5 rounded-xl bg-slate-200 hover:bg-slate-300 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 transition-colors shadow-sm inline-flex items-center gap-1 active:scale-[0.98] cursor-pointer"
                        title="Cancel selection"
                      >
                        <span>Cancel</span>
                      </button>
                    </div>
                  {:else}
                    <button
                      type="button"
                      onclick={() => selectFlightForLeg(f)}
                      class="font-bold uppercase text-xs px-6 py-3.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white active:scale-[0.98] transition-all whitespace-nowrap inline-flex items-center gap-1.5 shadow-sm cursor-pointer"
                    >
                      <span>{activeLeg === 'outbound' ? 'Select Outbound' : 'Select Return'}</span>
                      <span>&rarr;</span>
                    </button>
                  {/if}
                {:else}
                  <!-- One Way: Takes passenger to seat selection (Strictly Hard-Authorized) -->
                  <a
                    href={auth.isAuthenticated ? `/flights/${f.flight_id}/seats` : `/login?redirect=${encodeURIComponent(`/flights/${f.flight_id}/seats`)}`}
                    class="bg-sky-600 hover:bg-sky-500 active:scale-[0.98] text-white font-bold uppercase text-xs px-6 py-3.5 rounded-xl shadow-sm transition-all whitespace-nowrap inline-flex items-center gap-1.5"
                  >
                    <span>{auth.isAuthenticated ? 'Select Seats' : 'Sign In to Select Seats'}</span>
                    <span>&rarr;</span>
                  </a>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>
  </section>
</div>
