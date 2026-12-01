<script lang="ts">
  import { onMount } from 'svelte';
  import { adminApi, type AdminOverview, type Plane } from '../lib/api/admin';
  import { flightsApi } from '../lib/api/flights';
  import { auth } from '../lib/state/auth.svelte';
  import { router } from '../lib/router/router.svelte';
  import type { Airport } from '../lib/types/flight';

  let { initialTab = 'telemetry' }: { initialTab?: 'telemetry' | 'fleet' | 'flights' } = $props();

  let activeTab = $state<'telemetry' | 'fleet' | 'flights'>('telemetry');

  // Telemetry & Overview state
  let overview = $state<AdminOverview | null>(null);
  let metrics = $state<any>(null);
  let isLoadingMetrics = $state(true);
  let metricsError = $state<string | null>(null);

  // Fleet state
  let planes = $state<Plane[]>([]);
  let planesTotal = $state(0);
  let planesPage = $state(1);
  let isLoadingPlanes = $state(false);
  let fleetError = $state<string | null>(null);
  let fleetSuccess = $state<string | null>(null);

  let newTailNumber = $state('');
  let newPlaneModel = $state('Boeing 737-800');
  let newTotalSeats = $state(200);
  let isCreatingPlane = $state(false);

  // Flight Operations state
  let airports = $state<Airport[]>([]);
  let flightNumber = $state('');
  let flightPlaneId = $state(1);
  let depAirport = $state('JFK');
  let arrAirport = $state('LAX');
  let depTime = $state('');
  let arrTime = $state('');
  let isCreatingFlight = $state(false);
  let flightOpError = $state<string | null>(null);
  let flightOpSuccess = $state<string | null>(null);

  let statusFlightId = $state('');
  let statusNewValue = $state('SCHEDULED');
  let isUpdatingStatus = $state(false);

  $effect(() => {
    activeTab = initialTab;
  });

  function switchTab(tab: 'telemetry' | 'fleet' | 'flights') {
    activeTab = tab;
    if (tab === 'telemetry') router.navigate('/admin/metrics', true);
    else if (tab === 'fleet') router.navigate('/admin/fleet', true);
    else router.navigate('/admin/flights', true);
  }

  async function fetchAdminTelemetry() {
    if (!auth.isAdmin) return;
    isLoadingMetrics = true;
    metricsError = null;
    try {
      const [ov, met] = await Promise.all([
        adminApi.getOverview(),
        adminApi.getMetrics(),
      ]);
      overview = ov;
      metrics = met;
    } catch (err: any) {
      metricsError = err.message || 'Failed to fetch admin telemetry';
    } finally {
      isLoadingMetrics = false;
    }
  }

  async function fetchPlanes(page = planesPage) {
    if (!auth.isAdmin) return;
    isLoadingPlanes = true;
    fleetError = null;
    try {
      const res = await adminApi.listPlanes(page, 15);
      planes = res.planes;
      planesTotal = res.total;
      planesPage = res.page;
    } catch (err: any) {
      fleetError = err.message || 'Failed to load fleet aircraft';
    } finally {
      isLoadingPlanes = false;
    }
  }

  async function handleCreatePlane(e: Event) {
    e.preventDefault();
    fleetError = null;
    fleetSuccess = null;
    isCreatingPlane = true;
    try {
      const created = await adminApi.createPlane({
        tail_number: newTailNumber.trim().toUpperCase(),
        model: newPlaneModel.trim(),
        total_seats: Number(newTotalSeats),
      });
      fleetSuccess = `Registered aircraft ${created.tail_number} (${created.model}, ${created.total_seats} seats) with ID #${created.plane_id}.`;
      newTailNumber = '';
      await Promise.all([fetchPlanes(1), fetchAdminTelemetry()]);
    } catch (err: any) {
      fleetError = err.message || 'Failed to register plane';
    } finally {
      isCreatingPlane = false;
    }
  }

  async function handleCreateFlight(e: Event) {
    e.preventDefault();
    flightOpError = null;
    flightOpSuccess = null;
    if (depAirport === arrAirport) {
      flightOpError = 'Departure and arrival airports must be different.';
      return;
    }
    if (!depTime || !arrTime) {
      flightOpError = 'Departure and arrival timestamps are required.';
      return;
    }
    isCreatingFlight = true;
    try {
      const created = await adminApi.createFlight({
        flight_number: flightNumber.trim().toUpperCase(),
        plane_id: Number(flightPlaneId),
        departure_airport: depAirport,
        arrival_airport: arrAirport,
        departure_time: new Date(depTime).toISOString(),
        arrival_time: new Date(arrTime).toISOString(),
        status: 'SCHEDULED',
      });
      flightOpSuccess = `Scheduled flight ${created.flight_number} (ID #${created.flight_id}): ${depAirport} → ${arrAirport}.`;
      flightNumber = '';
      await fetchAdminTelemetry();
    } catch (err: any) {
      flightOpError = err.message || 'Failed to schedule flight';
    } finally {
      isCreatingFlight = false;
    }
  }

  async function handleUpdateFlightStatus(e: Event) {
    e.preventDefault();
    flightOpError = null;
    flightOpSuccess = null;
    const fid = parseInt(statusFlightId, 10);
    if (!fid || fid < 1) {
      flightOpError = 'Please enter a valid numeric Flight ID.';
      return;
    }
    isUpdatingStatus = true;
    try {
      const updated = await adminApi.updateFlightStatus(fid, statusNewValue);
      flightOpSuccess = `Updated Flight #${updated.flight_id} (${updated.flight_number}) status to ${updated.status}.`;
      await fetchAdminTelemetry();
    } catch (err: any) {
      flightOpError = err.message || 'Failed to update flight status';
    } finally {
      isUpdatingStatus = false;
    }
  }

  onMount(() => {
    if (!auth.isAdmin) return;
    activeTab = initialTab;
    fetchAdminTelemetry();
    fetchPlanes(1);
    flightsApi.getAirports().then((list) => (airports = list)).catch(() => {});

    const now = new Date();
    const depDefault = new Date(now.getTime() + 24 * 3600 * 1000);
    const arrDefault = new Date(depDefault.getTime() + 3 * 3600 * 1000);
    depTime = depDefault.toISOString().slice(0, 16);
    arrTime = arrDefault.toISOString().slice(0, 16);

    const interval = setInterval(fetchAdminTelemetry, 5000);
    return () => clearInterval(interval);
  });
</script>

<div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
  <!-- Admin Header -->
  <div class="bg-slate-900 text-white rounded-2xl p-6 border border-slate-800 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
    <div class="space-y-1">
      <div class="flex items-center gap-2.5">
        <span class="px-2.5 py-0.5 rounded bg-amber-500 text-slate-950 font-mono text-[11px] font-extrabold uppercase tracking-wider">
          Admin Workspace
        </span>
        <span class="font-mono text-xs text-slate-400">
          Signed in as {auth.customer?.email}
        </span>
      </div>
      <h1 class="text-2xl font-extrabold tracking-tight font-sans">
        SkyPal Operations & Infrastructure Console
      </h1>
      <p class="text-xs text-slate-400">
        Restricted administrative console for real-time telemetry, fleet aircraft management, and flight scheduling.
      </p>
    </div>

    <div class="flex items-center gap-2 bg-slate-800 p-1 rounded-xl border border-slate-700 self-start md:self-auto">
      <button
        type="button"
        onclick={() => switchTab('telemetry')}
        class="px-3.5 py-2 text-xs font-bold uppercase rounded-lg transition-all cursor-pointer {activeTab === 'telemetry' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-300 hover:text-white'}"
      >
        Telemetry
      </button>
      <button
        type="button"
        onclick={() => switchTab('fleet')}
        class="px-3.5 py-2 text-xs font-bold uppercase rounded-lg transition-all cursor-pointer {activeTab === 'fleet' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-300 hover:text-white'}"
      >
        Fleet Catalog
      </button>
      <button
        type="button"
        onclick={() => switchTab('flights')}
        class="px-3.5 py-2 text-xs font-bold uppercase rounded-lg transition-all cursor-pointer {activeTab === 'flights' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-300 hover:text-white'}"
      >
        Flight Ops
      </button>
    </div>
  </div>

  <!-- Platform Overview KPI Strip -->
  {#if overview}
    <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Passengers</div>
        <div class="font-mono text-2xl font-bold text-slate-900 dark:text-white mt-1">{overview.total_users.toLocaleString()}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Admins</div>
        <div class="font-mono text-2xl font-bold text-amber-600 dark:text-amber-400 mt-1">{overview.total_admins}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Fleet Planes</div>
        <div class="font-mono text-2xl font-bold text-slate-900 dark:text-white mt-1">{overview.total_planes.toLocaleString()}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Scheduled Flights</div>
        <div class="font-mono text-2xl font-bold text-sky-600 dark:text-sky-400 mt-1">{overview.scheduled_flights.toLocaleString()}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Bookings</div>
        <div class="font-mono text-2xl font-bold text-slate-900 dark:text-white mt-1">{overview.total_bookings.toLocaleString()}</div>
      </div>
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm">
        <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Active Tickets</div>
        <div class="font-mono text-2xl font-bold text-emerald-600 dark:text-emerald-400 mt-1">{overview.active_tickets.toLocaleString()}</div>
      </div>
    </div>
  {/if}

  {#if activeTab === 'telemetry'}
    <div class="flex items-center justify-between">
      <h2 class="text-sm font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 font-mono">
        Infrastructure Health & Stream Telemetry
      </h2>
      <button
        type="button"
        onclick={fetchAdminTelemetry}
        class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-3.5 py-1.5 rounded-lg transition-colors cursor-pointer"
      >
        {isLoadingMetrics ? 'Polling...' : 'Refresh Telemetry'}
      </button>
    </div>

    {#if metricsError}
      <div class="p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
        {metricsError}
      </div>
    {/if}

    {#if metrics}
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
          <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Redis Stream Lag</div>
          <div class="font-mono text-3xl font-bold text-slate-900 dark:text-white mt-2">
            {metrics.redis?.consumer_group_lag ?? 0}
          </div>
          <div class="text-[11px] text-slate-500 mt-1 font-mono">
            Queue ({metrics.redis?.stream_name || 'stream:db_writes'})
          </div>
        </div>

        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
          <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">PgBouncer Ping Latency</div>
          <div class="font-mono text-3xl font-bold text-emerald-600 dark:text-emerald-400 mt-2">
            {metrics.database?.ping_ms != null ? `${metrics.database.ping_ms} ms` : 'Sub-5ms'}
          </div>
          <div class="text-[11px] text-slate-500 mt-1 font-mono">
            Transaction Pool Mode &middot; asyncpg cache=0
          </div>
        </div>

        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
          <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">Stream Micro-Batching</div>
          <div class="font-mono text-2xl font-bold text-slate-900 dark:text-white mt-2">
            {metrics.stream_worker?.min_batch_size ?? 1} &rarr; {metrics.stream_worker?.max_batch_size ?? 50}
          </div>
          <div class="text-[11px] text-slate-500 mt-1 font-mono">
            Group: {metrics.stream_worker?.consumer_group || 'db_writers'}
          </div>
        </div>

        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
          <div class="text-[11px] font-mono uppercase text-slate-400 font-bold">MinIO S3 Vault</div>
          <div class="font-mono text-3xl font-bold text-emerald-600 dark:text-emerald-400 mt-2">
            {metrics.minio?.status === 'UP' ? 'ONLINE' : 'CHECK'}
          </div>
          <div class="text-[11px] text-slate-500 mt-1 font-mono">
            Bucket: {metrics.minio?.bucket || 'tickets'}
          </div>
        </div>
      </div>

      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-6 shadow-sm">
        <div class="font-mono text-xs uppercase font-bold text-slate-400 mb-3">Live Telemetry JSON Payload</div>
        <pre class="bg-slate-50 dark:bg-slate-950 p-4 rounded-lg text-xs font-mono text-slate-800 dark:text-slate-200 overflow-x-auto border border-slate-200 dark:border-slate-800">{JSON.stringify(metrics, null, 2)}</pre>
      </div>
    {/if}

  {:else if activeTab === 'fleet'}
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <!-- Register Plane Form -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm space-y-4 h-fit">
        <h2 class="text-base font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono border-b border-slate-200 dark:border-slate-800 pb-3">
          Register New Aircraft
        </h2>

        {#if fleetError}
          <div class="p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
            {fleetError}
          </div>
        {/if}
        {#if fleetSuccess}
          <div class="p-3 bg-emerald-100 dark:bg-emerald-900 border border-emerald-300 dark:border-emerald-700 text-emerald-900 dark:text-emerald-100 text-xs font-semibold rounded-xl">
            {fleetSuccess}
          </div>
        {/if}

        <form onsubmit={handleCreatePlane} class="space-y-4">
          <div>
            <label for="plane-tail" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
              Tail Number
            </label>
            <input
              id="plane-tail"
              type="text"
              bind:value={newTailNumber}
              placeholder="e.g. N9001AA"
              required
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono uppercase"
            />
          </div>
          <div>
            <label for="plane-model" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
              Aircraft Model
            </label>
            <input
              id="plane-model"
              type="text"
              bind:value={newPlaneModel}
              required
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm"
            />
          </div>
          <div>
            <label for="plane-seats" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
              Total Seats (10 - 800)
            </label>
            <input
              id="plane-seats"
              type="number"
              min="10"
              max="800"
              bind:value={newTotalSeats}
              required
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
            />
          </div>
          <button
            type="submit"
            disabled={isCreatingPlane}
            class="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase tracking-wider text-xs py-3 rounded-xl shadow-sm transition-all disabled:opacity-50 cursor-pointer"
          >
            {isCreatingPlane ? 'Registering...' : 'Register Aircraft'}
          </button>
        </form>
      </div>

      <!-- Planes Table -->
      <div class="lg:col-span-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm space-y-4">
        <div class="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-3">
          <h2 class="text-base font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono">
            Fleet Inventory ({planesTotal} Aircraft)
          </h2>
          <div class="flex items-center gap-2 text-xs font-mono">
            <button
              type="button"
              disabled={planesPage <= 1 || isLoadingPlanes}
              onclick={() => fetchPlanes(planesPage - 1)}
              class="px-3 py-1 rounded-lg border border-slate-300 dark:border-slate-700 disabled:opacity-40 cursor-pointer"
            >
              Prev
            </button>
            <span>Page {planesPage}</span>
            <button
              type="button"
              disabled={planesPage * 15 >= planesTotal || isLoadingPlanes}
              onclick={() => fetchPlanes(planesPage + 1)}
              class="px-3 py-1 rounded-lg border border-slate-300 dark:border-slate-700 disabled:opacity-40 cursor-pointer"
            >
              Next
            </button>
          </div>
        </div>

        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs font-mono">
            <thead class="border-b border-slate-200 dark:border-slate-800 text-slate-500 uppercase">
              <tr>
                <th class="py-2.5 px-3">Plane ID</th>
                <th class="py-2.5 px-3">Tail Number</th>
                <th class="py-2.5 px-3">Model</th>
                <th class="py-2.5 px-3">Total Seats</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              {#each planes as p}
                <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td class="py-2.5 px-3 font-bold">#{p.plane_id}</td>
                  <td class="py-2.5 px-3 font-bold text-sky-600 dark:text-sky-400">{p.tail_number}</td>
                  <td class="py-2.5 px-3 font-sans">{p.model}</td>
                  <td class="py-2.5 px-3">{p.total_seats}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      </div>
    </div>

  {:else if activeTab === 'flights'}
    {#if flightOpError}
      <div class="p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
        {flightOpError}
      </div>
    {/if}
    {#if flightOpSuccess}
      <div class="p-3 bg-emerald-100 dark:bg-emerald-900 border border-emerald-300 dark:border-emerald-700 text-emerald-900 dark:text-emerald-100 text-xs font-semibold rounded-xl">
        {flightOpSuccess}
      </div>
    {/if}

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <!-- Schedule New Flight -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm space-y-4">
        <h2 class="text-base font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono border-b border-slate-200 dark:border-slate-800 pb-3">
          Schedule New Commercial Flight
        </h2>

        <form onsubmit={handleCreateFlight} class="space-y-4">
          <div class="grid grid-cols-2 gap-3">
            <div>
              <label for="op-fno" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Flight Number
              </label>
              <input
                id="op-fno"
                type="text"
                bind:value={flightNumber}
                placeholder="e.g. SK9012"
                required
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono uppercase"
              />
            </div>
            <div>
              <label for="op-plane" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Plane ID
              </label>
              <input
                id="op-plane"
                type="number"
                min="1"
                bind:value={flightPlaneId}
                required
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
              />
            </div>
          </div>

          <div class="grid grid-cols-2 gap-3">
            <div>
              <label for="op-dep-ap" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Departure Airport
              </label>
              <select
                id="op-dep-ap"
                bind:value={depAirport}
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
              >
                {#if airports.length === 0}
                  <option value="JFK">JFK</option>
                  <option value="LAX">LAX</option>
                {:else}
                  {#each airports as a}
                    <option value={a.code}>{a.code} — {a.city}</option>
                  {/each}
                {/if}
              </select>
            </div>
            <div>
              <label for="op-arr-ap" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Arrival Airport
              </label>
              <select
                id="op-arr-ap"
                bind:value={arrAirport}
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
              >
                {#if airports.length === 0}
                  <option value="LAX">LAX</option>
                  <option value="JFK">JFK</option>
                {:else}
                  {#each airports as a}
                    <option value={a.code}>{a.code} — {a.city}</option>
                  {/each}
                {/if}
              </select>
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label for="op-dep-time" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Departure Time
              </label>
              <input
                id="op-dep-time"
                type="datetime-local"
                bind:value={depTime}
                required
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
              />
            </div>
            <div>
              <label for="op-arr-time" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
                Arrival Time
              </label>
              <input
                id="op-arr-time"
                type="datetime-local"
                bind:value={arrTime}
                required
                class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={isCreatingFlight}
            class="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase tracking-wider text-xs py-3 rounded-xl shadow-sm transition-all disabled:opacity-50 cursor-pointer"
          >
            {isCreatingFlight ? 'Scheduling...' : 'Schedule Flight & Initialize Seats'}
          </button>
        </form>
      </div>

      <!-- Update Flight Status -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm space-y-4 h-fit">
        <h2 class="text-base font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono border-b border-slate-200 dark:border-slate-800 pb-3">
          Update Flight Status
        </h2>

        <form onsubmit={handleUpdateFlightStatus} class="space-y-4">
          <div>
            <label for="st-fid" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
              Flight ID
            </label>
            <input
              id="st-fid"
              type="number"
              min="1"
              bind:value={statusFlightId}
              placeholder="e.g. 210"
              required
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
            />
          </div>

          <div>
            <label for="st-val" class="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 mb-1">
              New Operational Status
            </label>
            <select
              id="st-val"
              bind:value={statusNewValue}
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl px-3.5 py-2.5 text-sm font-mono"
            >
              <option value="SCHEDULED">SCHEDULED</option>
              <option value="DELAYED">DELAYED</option>
              <option value="DEPARTED">DEPARTED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={isUpdatingStatus}
            class="w-full bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-200 font-bold uppercase tracking-wider text-xs py-3 rounded-xl shadow-sm transition-all disabled:opacity-50 cursor-pointer"
          >
            {isUpdatingStatus ? 'Updating...' : 'Apply Status Change'}
          </button>
        </form>
      </div>
    </div>
  {/if}
</div>
