<script lang="ts">
  import { onMount } from 'svelte';
  import { flightsApi } from '../lib/api/flights';
  import type { Airport, FeaturedRoute } from '../lib/types/flight';
  import { router } from '../lib/router/router.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import { searchMemory } from '../lib/state/searchMemory.svelte';
  import AirportSearchInput from '../lib/components/common/AirportSearchInput.svelte';

  let airports = $state<Airport[]>([]);
  let featuredRoutes = $state<FeaturedRoute[]>([]);
  
  // Initialize from search memory (empty on fresh load, remembered if previously searched)
  let origin = $state(searchMemory.origin || '');
  let destination = $state(searchMemory.destination || '');
  
  // Format today's date in YYYY-MM-DD
  const todayStr = new Date().toISOString().split('T')[0];
  let departureDate = $state(searchMemory.departureDate || todayStr);
  
  // Return date starts empty (no unwanted autocompletion)
  let returnDate = $state(searchMemory.returnDate || '');
  
  let selectedTripType = $state<'oneway' | 'roundtrip'>(searchMemory.tripType || 'oneway');
  let searchError = $state<string | null>(null);

  onMount(async () => {
    try {
      const [airportData, routeData] = await Promise.all([
        flightsApi.getAirports().catch(() => []),
        flightsApi.getFeaturedRoutes().catch(() => []),
      ]);
      airports = airportData;
      featuredRoutes = routeData;
    } catch (e) {
      console.error('Failed to load initial airport data', e);
    }
  });

  function swapAirports() {
    const temp = origin;
    origin = destination;
    destination = temp;
  }

  function pickCorridor(orig: string, dest: string) {
    origin = orig;
    destination = dest;
  }

  function handleFindFlights() {
    if (!origin || !destination) {
      searchError = 'Please specify both departure origin and arrival destination.';
      return;
    }
    if (origin.toUpperCase() === destination.toUpperCase()) {
      searchError = 'Departure origin and arrival destination must be different airports.';
      return;
    }
    if (selectedTripType === 'roundtrip' && returnDate && departureDate && returnDate < departureDate) {
      searchError = 'Return date must be on or after departure date.';
      return;
    }

    searchError = null;

    // Save to search memory for when user returns
    searchMemory.setSearch({
      origin: origin.toUpperCase(),
      destination: destination.toUpperCase(),
      departureDate,
      returnDate: selectedTripType === 'roundtrip' ? returnDate : undefined,
      tripType: selectedTripType,
    });

    // Navigate to Flights & Schedules page with according query parameters
    let targetUrl = `/routes?origin=${origin.toUpperCase()}&destination=${destination.toUpperCase()}`;
    if (departureDate) {
      targetUrl += `&date=${departureDate}`;
    }
    if (selectedTripType === 'roundtrip') {
      targetUrl += `&trip_type=roundtrip`;
      if (returnDate) {
        targetUrl += `&return_date=${returnDate}`;
      }
    }

    router.navigate(targetUrl);
  }
</script>

<div class="relative overflow-hidden bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white transition-colors duration-200">
  <!-- Atmospheric Aviation Hero Image Background with Adaptive Theme Opacity -->
  <div
    class="absolute inset-0 bg-cover bg-center opacity-15 dark:opacity-35 transform scale-105 transition-transform duration-1000 pointer-events-none"
    style="background-image: url('/hero-airplane.jpg');"
  ></div>

  <!-- Adaptive Theme Gradient Overlays -->
  <div class="absolute inset-0 bg-slate-50/90 dark:bg-slate-950/90 pointer-events-none"></div>

  <!-- Main Content Container: Prominent, Grand Homepage Hero Presentation -->
  <div class="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 pt-10 sm:pt-14 pb-16 sm:pb-20 relative z-10 w-full space-y-8 sm:space-y-10">
    <!-- Welcoming Hero Branding & Headline (Bigger & More Impactful) -->
    <div class="max-w-4xl space-y-5">
      <h1 class="text-4xl sm:text-6xl lg:text-7xl font-extrabold tracking-tight text-slate-900 dark:text-white font-sans leading-[1.08]">
        Where Will You <span class="text-sky-600 dark:text-sky-400">Fly Next?</span>
      </h1>

      <p class="text-lg sm:text-xl text-slate-600 dark:text-slate-300 leading-relaxed font-sans max-w-2xl">
        Simple, seamless commercial flight booking between major hubs across The World.
      </p>

      <!-- Welcoming Authentication Action for Guests & Logged-in Customers -->
      <div class="pt-2">
        {#if auth.isAuthenticated}
          <div class="inline-flex items-center gap-3 px-5 py-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-sm shadow-sm">
            <span class="w-2.5 h-2.5 rounded-full {auth.isAdmin ? 'bg-amber-500' : 'bg-emerald-500'}"></span>
            <span class="text-slate-700 dark:text-slate-300">Welcome back, <strong class="text-slate-900 dark:text-white font-mono">{auth.customer?.email}</strong></span>
            {#if auth.isAdmin}
              <a href="/admin" class="text-amber-600 dark:text-amber-400 hover:underline font-bold ml-2">
                Open Admin Console &rarr;
              </a>
            {:else}
              <a href="/my-bookings" class="text-sky-600 dark:text-sky-400 hover:underline font-bold ml-2">
                View My Bookings &rarr;
              </a>
            {/if}
          </div>
        {:else}
          <div class="flex flex-wrap items-center gap-4">
            <a
              href="/login"
              class="inline-flex items-center gap-2 bg-sky-600 hover:bg-sky-500 text-white font-bold text-sm uppercase tracking-wider px-6 py-3.5 rounded-xl shadow-sm transition-all active:scale-[0.98]"
            >
              <span>Sign In to Your Account</span>
              <span>&rarr;</span>
            </a>
            <span class="text-sm text-slate-500 dark:text-slate-400 font-medium">to access saved bookings and instant boarding passes</span>
          </div>
        {/if}
      </div>
    </div>

    <!-- Clean, Focused Search Console Card -->
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 sm:p-7 shadow-xl text-slate-900 dark:text-white transition-all">
      <!-- Search Console Header: Trip Type + Quick Navigation Links -->
      <div class="flex flex-col sm:flex-row sm:items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-4 mb-5 gap-4">
        <!-- Trip Type Selector -->
        <div class="flex items-center gap-2">
          <button
            type="button"
            onclick={() => (selectedTripType = 'oneway')}
            class="px-4 py-2 text-xs font-bold uppercase rounded-lg transition-all {selectedTripType === 'oneway' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800'}"
          >
            One Way
          </button>
          <button
            type="button"
            onclick={() => (selectedTripType = 'roundtrip')}
            class="px-4 py-2 text-xs font-bold uppercase rounded-lg transition-all {selectedTripType === 'roundtrip' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800'}"
          >
            Round Trip
          </button>
        </div>

        <!-- Quick Links -->
        <div class="flex items-center gap-4 text-xs font-medium text-slate-500 dark:text-slate-400">
          <a href="/my-bookings" class="hover:text-sky-600 dark:hover:text-sky-400 transition-colors flex items-center gap-1.5 font-semibold">
            <span>My Trips</span>
          </a>
          <span class="text-slate-300 dark:text-slate-700">|</span>
          <a href="/routes" class="hover:text-sky-600 dark:hover:text-sky-400 transition-colors flex items-center gap-1.5 font-semibold">
            <span>Explore All Routes &rarr;</span>
          </a>
        </div>
      </div>

      <!-- Search Inputs Grid -->
      <form onsubmit={(e) => { e.preventDefault(); handleFindFlights(); }} class="space-y-4">
        <div class="grid grid-cols-1 md:grid-cols-12 gap-4 items-end">
          <!-- Departure Origin (Typeable Search Input with Grayish Hint) -->
          <div class="md:col-span-5">
            <AirportSearchInput
              id="home-search-origin"
              label="From (Departure Origin)"
              bind:value={origin}
              {airports}
              placeholder="e.g. JFK or New York"
            />
          </div>

          <!-- Swap Button -->
          <div class="md:col-span-2 flex items-center justify-center">
            <button
              type="button"
              onclick={swapAirports}
              title="Swap Departure and Arrival Airports"
              class="w-11 h-11 rounded-full border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:text-sky-600 dark:hover:text-sky-400 hover:border-sky-500 hover:rotate-180 transition-all duration-300 flex items-center justify-center shadow-sm mb-0.5 cursor-pointer"
            >
              <span class="text-lg font-bold">⇄</span>
            </button>
          </div>

          <!-- Arrival Destination (Typeable Search Input with Grayish Hint) -->
          <div class="md:col-span-5">
            <AirportSearchInput
              id="home-search-dest"
              label="To (Arrival Destination)"
              bind:value={destination}
              {airports}
              placeholder="e.g. LAX or Los Angeles"
            />
          </div>
        </div>

        <!-- Date Inputs & Submit Row (Compact, Right-Sized Date Slots) -->
        <div class="flex flex-col sm:flex-row items-end justify-between gap-4 pt-1">
          <div class="flex flex-col sm:flex-row items-end gap-4 w-full sm:w-auto">
            <!-- Departure Date (Compact Width) -->
            <div class="w-full sm:w-56">
              <label for="home-dep-date" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1.5 font-sans">
                Departure Date
              </label>
              <input
                id="home-dep-date"
                type="date"
                bind:value={departureDate}
                min={todayStr}
                class="w-full bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-4 py-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans shadow-sm"
              />
            </div>

            <!-- Return Date (Only shown when Round Trip is selected) -->
            {#if selectedTripType === 'roundtrip'}
              <div class="w-full sm:w-56">
                <label for="home-return-date" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1.5 font-sans">
                  Return Date
                </label>
                <input
                  id="home-return-date"
                  type="date"
                  bind:value={returnDate}
                  min={departureDate || todayStr}
                  class="w-full bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-4 py-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans shadow-sm"
                />
              </div>
            {/if}
          </div>

          <!-- Find Flights Button -->
          <div class="w-full sm:w-56">
            <button
              type="submit"
              class="w-full bg-sky-600 hover:bg-sky-500 active:scale-[0.99] text-white font-bold uppercase tracking-wider py-4 px-6 rounded-xl text-xs transition-all shadow-sm flex items-center justify-center gap-2 cursor-pointer"
            >
              <span>Find Flights</span>
              <span>&rarr;</span>
            </button>
          </div>
        </div>
      </form>

      {#if searchError}
        <div class="mt-4 p-3.5 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
          {searchError}
        </div>
      {/if}

      <!-- Popular Hub Corridors (Clean & Uncluttered) -->
      {#if featuredRoutes.length > 0}
        <div class="mt-5 pt-4 border-t border-slate-200 dark:border-slate-800 flex flex-wrap items-center gap-2">
          <span class="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 font-sans mr-2">
            Popular Hub Corridors:
          </span>
          {#each featuredRoutes as r}
            <button
              type="button"
              onclick={() => pickCorridor(r.origin, r.destination)}
              class="px-3 py-1.5 rounded-full text-xs font-semibold transition-all duration-150 {origin === r.origin && destination === r.destination ? 'bg-sky-600 text-white shadow-sm' : 'bg-slate-100 hover:bg-slate-200 text-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 dark:text-slate-300'}"
            >
              {r.origin} ⇄ {r.destination}
              <span class="text-[10px] opacity-75 font-normal ml-1">({r.daily_flights_count} daily)</span>
            </button>
          {/each}
        </div>
      {/if}
    </div>
  </div>
</div>
