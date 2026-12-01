<script lang="ts">
  import { untrack } from 'svelte';
  import { activeBooking } from '../lib/state/booking.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import { authApi } from '../lib/api/auth';
  import { bookingsApi } from '../lib/api/bookings';
  import { router } from '../lib/router/router.svelte';
  import type { BookingResponse } from '../lib/types/booking';

  let { onBookingSuccess, onBackToSeats }: {
    onBookingSuccess?: (booking: BookingResponse) => void;
    onBackToSeats?: () => void;
  } = $props();

  function createPassengerList(
    count: number,
    existing: Array<{ firstName: string; lastName: string }>,
    customer: any,
    isReturn = false,
    outboundList: Array<{ firstName: string; lastName: string }> = []
  ): Array<{ firstName: string; lastName: string }> {
    const result: Array<{ firstName: string; lastName: string }> = [];
    for (let i = 0; i < count; i++) {
      if (existing && existing[i] && (existing[i].firstName || existing[i].lastName)) {
        result.push({ firstName: existing[i].firstName, lastName: existing[i].lastName });
      } else if (isReturn && outboundList && outboundList[i] && (outboundList[i].firstName || outboundList[i].lastName)) {
        result.push({ firstName: outboundList[i].firstName, lastName: outboundList[i].lastName });
      } else if (i === 0 && customer) {
        result.push({
          firstName: customer.first_name || '',
          lastName: customer.last_name || '',
        });
      } else {
        result.push({ firstName: '', lastName: '' });
      }
    }
    return result;
  }

  // Outbound & Return Passenger Ticket Fields (synchronously initialized to match selected seats)
  const initialOutbound = createPassengerList(activeBooking.outboundSeats.length, [], auth.customer);
  let outboundPassengers = $state<Array<{ firstName: string; lastName: string }>>(initialOutbound);
  let returnPassengers = $state<Array<{ firstName: string; lastName: string }>>(
    createPassengerList(activeBooking.returnSeats.length, [], auth.customer, true, initialOutbound)
  );
  let email = $state(auth.customer?.email || '');
  let isAsyncMode = $state(false);

  // Inline Auth State (when user is not signed in)
  let authTab = $state<'login' | 'register'>('login');
  let authEmail = $state('');
  let authPassword = $state('');
  let regFirstName = $state('');
  let regLastName = $state('');
  let regCity = $state('Dallas');
  let regDob = $state('1995-05-15');
  let isAuthenticating = $state(false);
  let authInlineError = $state<string | null>(null);

  let isSubmitting = $state(false);
  let checkoutError = $state<string | null>(null);
  let pendingEventId = $state<string | null>(null);

  // Sync passenger forms whenever authenticated user or selected seats change
  $effect(() => {
    const outCount = activeBooking.outboundSeats.length;
    const retCount = activeBooking.returnSeats.length;
    const customer = auth.customer;

    untrack(() => {
      // 1. Sync Outbound Passengers
      if (outboundPassengers.length !== outCount) {
        outboundPassengers = createPassengerList(outCount, outboundPassengers, customer);
      } else if (customer && outboundPassengers.length > 0 && !outboundPassengers[0].firstName && !outboundPassengers[0].lastName) {
        outboundPassengers[0].firstName = customer.first_name || '';
        outboundPassengers[0].lastName = customer.last_name || '';
      }

      // 2. Sync Return Passengers
      if (returnPassengers.length !== retCount) {
        returnPassengers = createPassengerList(retCount, returnPassengers, customer, true, outboundPassengers);
      } else if (customer && returnPassengers.length > 0 && !returnPassengers[0].firstName && !returnPassengers[0].lastName) {
        returnPassengers[0].firstName = customer.first_name || '';
        returnPassengers[0].lastName = customer.last_name || '';
      }

      // 3. Sync Email
      if (customer && !email) {
        email = customer.email || '';
      }
    });
  });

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

  function formatTime(seconds: number): string {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  function handleBack() {
    if (onBackToSeats) {
      onBackToSeats();
    } else if (activeBooking.outboundFlight) {
      const retQuery = activeBooking.returnFlight ? `?return_flight_id=${activeBooking.returnFlight.flight_id}` : '';
      router.navigate(`/flights/${activeBooking.outboundFlight.flight_id}/seats${retQuery}`);
    } else {
      router.navigate('/routes');
    }
  }

  async function handleInlineAuth(e: Event) {
    e.preventDefault();
    isAuthenticating = true;
    authInlineError = null;

    try {
      if (authTab === 'login') {
        const res = await authApi.login({
          email: authEmail.trim(),
          password: authPassword,
        });
        auth.setSession(res.access_token, res.customer);
      } else {
        await authApi.register({
          first_name: regFirstName.trim(),
          last_name: regLastName.trim(),
          email: authEmail.trim(),
          password: authPassword,
          city: regCity.trim() || 'New York',
          country: 'USA',
          date_of_birth: regDob,
        });
        const loginRes = await authApi.login({
          email: authEmail.trim(),
          password: authPassword,
        });
        auth.setSession(loginRes.access_token, loginRes.customer);
      }
    } catch (err: any) {
      authInlineError = err.message || 'Authentication failed. Please verify credentials.';
    } finally {
      isAuthenticating = false;
    }
  }

  async function handleCheckout() {
    if (activeBooking.selectedSeats.length === 0 || !activeBooking.holdToken) {
      checkoutError = 'No active seat reservation. Please select seats first.';
      return;
    }

    if (!auth.isAuthenticated || !auth.customer?.customer_id) {
      checkoutError = 'Authentication required. Please sign in or create an account to complete ticket purchase.';
      return;
    }

    // Verify all outbound passenger names
    for (let i = 0; i < activeBooking.outboundSeats.length; i++) {
      const p = outboundPassengers[i];
      const fn = p?.firstName?.trim();
      const ln = p?.lastName?.trim();
      if (!fn || !ln) {
        checkoutError = `Please enter first and last name for Outbound Passenger ${i + 1} (Seat ${activeBooking.outboundSeats[i].seat_number}).`;
        return;
      }
    }

    // Verify all return passenger names
    for (let i = 0; i < activeBooking.returnSeats.length; i++) {
      const p = returnPassengers[i];
      const fn = p?.firstName?.trim();
      const ln = p?.lastName?.trim();
      if (!fn || !ln) {
        checkoutError = `Please enter first and last name for Return Passenger ${i + 1} (Seat ${activeBooking.returnSeats[i].seat_number}).`;
        return;
      }
    }

    isSubmitting = true;
    checkoutError = null;

    const ticketsPayload = [
      ...activeBooking.outboundSeats.map((seat, index) => {
        const p = outboundPassengers[index] || {
          firstName: auth.customer?.first_name || 'Passenger',
          lastName: auth.customer?.last_name || `${index + 1}`,
        };
        const fullName = `${(p.firstName || '').trim()} ${(p.lastName || '').trim()}`.trim() || 'Passenger';
        return {
          flight_seat_id: seat.flight_seat_id,
          passenger_name: fullName,
          price: Number(seat.final_price) || 185.0,
        };
      }),
      ...activeBooking.returnSeats.map((seat, index) => {
        const p = returnPassengers[index] || {
          firstName: auth.customer?.first_name || 'Passenger',
          lastName: auth.customer?.last_name || `${index + 1}`,
        };
        const fullName = `${(p.firstName || '').trim()} ${(p.lastName || '').trim()}`.trim() || 'Passenger';
        return {
          flight_seat_id: seat.flight_seat_id,
          passenger_name: fullName,
          price: Number(seat.final_price) || 185.0,
        };
      }),
    ];

    const payload = {
      customer_id: auth.customer.customer_id,
      hold_token: activeBooking.holdToken,
      tickets: ticketsPayload,
    };

    try {
      if (isAsyncMode) {
        // Asynchronous Redis Stream Ingestion (202 Accepted)
        const initRes = await bookingsApi.createBookingAsync(payload);
        pendingEventId = initRes.event_id;

        // Poll for the worker to commit to PostgreSQL
        setTimeout(async () => {
          try {
            const myBookings = await bookingsApi.getCustomerBookings();
            const latest = myBookings[0];
            if (latest) {
              activeBooking.setConfirmedBooking(latest);
              if (onBookingSuccess) onBookingSuccess(latest);
              router.navigate(`/booking-confirmation?pnr=${latest.booking_code}`);
              return;
            }
          } catch {}
          router.navigate('/my-bookings');
        }, 1500);
      } else {
        // Synchronous Ingestion (201 Created directly from PostgreSQL)
        const res = await bookingsApi.createBookingSync(payload);
        activeBooking.setConfirmedBooking(res);
        if (onBookingSuccess) onBookingSuccess(res);
        router.navigate(`/booking-confirmation?pnr=${res.booking_code}`);
      }
    } catch (err: any) {
      checkoutError = err.message || 'Booking purchase failed';
    } finally {
      isSubmitting = false;
    }
  }
</script>

<div class="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
  <div class="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-4">
    <div>
      <button
        type="button"
        onclick={handleBack}
        class="text-xs font-mono font-bold uppercase text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 mb-1 inline-block cursor-pointer"
      >
        ← Back to Cabin Map
      </button>
      <h1 class="text-xl sm:text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white font-sans">
        Flight Checkout & Ticketing
      </h1>
    </div>

    <!-- Active Hold Countdown -->
    {#if activeBooking.isHolding}
      <div class="bg-amber-500 text-slate-950 px-3.5 py-1.5 rounded-xl font-mono font-bold text-xs flex items-center gap-2 shadow-sm">
        <span>Seat Hold Remaining:</span>
        <span class="bg-slate-950 text-amber-400 px-2 py-0.5 rounded-md font-mono">
          {formatTime(activeBooking.secondsRemaining)}
        </span>
      </div>
    {/if}
  </div>

  {#if !activeBooking.isHolding && activeBooking.selectedSeats.length === 0}
    <!-- No Active Hold Notice -->
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-10 text-center space-y-4 shadow-sm">
      <div class="inline-block px-3 py-1 bg-amber-100 dark:bg-amber-900 text-amber-900 dark:text-amber-100 font-mono text-xs uppercase font-bold rounded">
        No Active Reservation
      </div>
      <h2 class="text-xl font-bold font-sans text-slate-900 dark:text-white">
        Select a Flight & Seat First
      </h2>
      <p class="text-xs sm:text-sm text-slate-500 max-w-md mx-auto">
        To complete checkout, please select an available flight from our schedule and lock in your seats via our real-time cabin map.
      </p>
      <div class="pt-3">
        <a
          href="/routes"
          class="inline-block bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase tracking-wider text-xs px-6 py-3 rounded-xl shadow-sm transition-all"
        >
          Browse Schedules & Routes →
        </a>
      </div>
    </div>
  {:else}
    {#if checkoutError}
      <div class="p-4 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
        {checkoutError}
      </div>
    {/if}

    <div class="grid grid-cols-1 md:grid-cols-3 gap-8">
      <!-- Passenger Details / Authentication Gate -->
      <div class="md:col-span-2 space-y-6">
        {#if !auth.isAuthenticated}
          <!-- Gated Authentication Block: Explicit Sign-In or Register -->
          <div class="bg-white dark:bg-slate-900 border-2 border-slate-900 dark:border-slate-700 rounded-2xl p-6 sm:p-7 space-y-5 shadow-sm">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 pb-4">
              <div>
                <span class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 block font-mono">
                  Identity Verification
                </span>
                <h2 class="text-lg font-bold text-slate-900 dark:text-white font-sans">
                  Sign In or Register to Book
                </h2>
              </div>
              <!-- Auth Mode Tabs -->
              <div class="flex items-center gap-1 bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
                <button
                  type="button"
                  onclick={() => (authTab = 'login')}
                  class="px-3.5 py-1.5 text-xs font-bold rounded-lg transition-all cursor-pointer {authTab === 'login' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}"
                >
                  Sign In
                </button>
                <button
                  type="button"
                  onclick={() => (authTab = 'register')}
                  class="px-3.5 py-1.5 text-xs font-bold rounded-lg transition-all cursor-pointer {authTab === 'register' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}"
                >
                  Create Account
                </button>
              </div>
            </div>

            <p class="text-xs text-slate-500 dark:text-slate-400 font-sans">
              A verified passenger account is required to associate ticket ownership, generate official PDF boarding passes in the vault, and manage reservations.
            </p>

            {#if authInlineError}
              <div class="p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
                {authInlineError}
              </div>
            {/if}

            <form onsubmit={handleInlineAuth} class="space-y-4">
              {#if authTab === 'register'}
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label for="reg-fname" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                      First Name
                    </label>
                    <input
                      id="reg-fname"
                      type="text"
                      bind:value={regFirstName}
                      placeholder="e.g. John"
                      required
                      class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                    />
                  </div>
                  <div>
                    <label for="reg-lname" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                      Last Name
                    </label>
                    <input
                      id="reg-lname"
                      type="text"
                      bind:value={regLastName}
                      placeholder="e.g. Doe"
                      required
                      class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                    />
                  </div>
                </div>
              {/if}

              <div>
                <label for="auth-email" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                  Email Address
                </label>
                <input
                  id="auth-email"
                  type="email"
                  bind:value={authEmail}
                  placeholder="e.g. traveler@example.com"
                  required
                  class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                />
              </div>

              <div>
                <label for="auth-pass" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                  Password
                </label>
                <input
                  id="auth-pass"
                  type="password"
                  bind:value={authPassword}
                  placeholder="••••••••"
                  required
                  class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                />
              </div>

              <button
                type="submit"
                disabled={isAuthenticating}
                class="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase tracking-wider text-xs py-3 rounded-xl shadow-sm transition-all disabled:opacity-50 cursor-pointer"
              >
                {isAuthenticating ? 'Authenticating...' : (authTab === 'login' ? 'Sign In & Unlock Checkout' : 'Create Account & Unlock Checkout')}
              </button>
            </form>
          </div>
        {:else}
          <!-- Authenticated Customer Profile Card -->
          <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 sm:p-7 space-y-6 shadow-sm">
            <div class="p-4 rounded-xl border border-emerald-300 dark:border-emerald-700 bg-emerald-100 dark:bg-emerald-900 text-emerald-900 dark:text-emerald-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <div class="text-xs font-bold uppercase tracking-wider flex items-center gap-2">
                  <span>✓ Verified SkyPal Account</span>
                  <span class="font-mono font-normal text-[11px] px-2 py-0.5 rounded bg-emerald-200 dark:bg-emerald-800 text-emerald-900 dark:text-emerald-100">
                    Customer ID #{auth.customer?.customer_id}
                  </span>
                </div>
                <div class="text-sm font-bold text-slate-900 dark:text-white mt-1 font-sans">
                  {auth.customer?.first_name} {auth.customer?.last_name} &bull; <span class="font-mono text-xs font-normal text-slate-700 dark:text-slate-300">{auth.customer?.email}</span>
                </div>
              </div>
              <button
                type="button"
                onclick={() => auth.logout()}
                class="text-xs font-bold text-slate-700 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white underline self-start sm:self-auto cursor-pointer font-sans"
              >
                Sign Out / Switch Account
              </button>
            </div>

            <!-- Outbound Passengers Section -->
            {#if activeBooking.outboundSeats.length > 0}
              <div class="space-y-4">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2 gap-2">
                  <div>
                    <h2 class="text-sm font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono flex items-center gap-2">
                      <span>Outbound Flight: {activeBooking.outboundFlight?.flight_number}</span>
                      <span class="text-xs text-slate-500 font-normal">({activeBooking.outboundFlight?.origin} → {activeBooking.outboundFlight?.destination})</span>
                    </h2>
                    {#if activeBooking.outboundFlight?.departure_time}
                      <div class="text-xs font-mono text-slate-500 dark:text-slate-400 mt-0.5">
                        Departure: {formatFlightDate(activeBooking.outboundFlight.departure_time)} &bull; {formatFlightTime(activeBooking.outboundFlight.departure_time)}
                      </div>
                    {/if}
                  </div>
                  <span class="text-xs text-emerald-600 dark:text-emerald-400 font-mono font-bold">
                    {activeBooking.outboundSeats.length} {activeBooking.outboundSeats.length === 1 ? 'Ticket' : 'Tickets'}
                  </span>
                </div>

                <div class="space-y-4">
                  {#each outboundPassengers as passenger, idx}
                    {@const seat = activeBooking.outboundSeats[idx]}
                    <div class="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800 space-y-3">
                      <div class="flex items-center justify-between">
                        <div class="font-bold text-xs uppercase font-mono text-slate-800 dark:text-slate-200 flex items-center gap-2">
                          <span class="w-5 h-5 rounded bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-[11px] flex items-center justify-center font-bold font-mono">
                            {idx + 1}
                          </span>
                          <span>Passenger {idx + 1} {idx === 0 ? '(Primary Traveler)' : ''}</span>
                        </div>
                        {#if seat}
                          <div class="flex items-center gap-2 font-mono text-xs">
                            <span class="font-bold text-slate-900 dark:text-white bg-slate-200 dark:bg-slate-700 px-2 py-0.5 rounded">
                              Seat {seat.seat_number}
                            </span>
                            <span class="text-slate-600 dark:text-slate-400 font-medium">
                              {seat.cabin_class} &middot; ${parseFloat(seat.final_price?.toString() || '185').toFixed(2)}
                            </span>
                          </div>
                        {/if}
                      </div>

                      <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div>
                          <label for={`out-fname-${idx}`} class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                            First Name
                          </label>
                          <input
                            id={`out-fname-${idx}`}
                            type="text"
                            bind:value={passenger.firstName}
                            placeholder="e.g. John"
                            class="w-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                            required
                          />
                        </div>
                        <div>
                          <label for={`out-lname-${idx}`} class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                            Last Name
                          </label>
                          <input
                            id={`out-lname-${idx}`}
                            type="text"
                            bind:value={passenger.lastName}
                            placeholder="e.g. Doe"
                            class="w-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                            required
                          />
                        </div>
                      </div>
                    </div>
                  {/each}
                </div>
              </div>
            {/if}

            <!-- Return Passengers Section (if round-trip) -->
            {#if activeBooking.returnSeats.length > 0}
              <div class="space-y-4 pt-4 border-t border-slate-200 dark:border-slate-800">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2 gap-2">
                  <div>
                    <h2 class="text-sm font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono flex items-center gap-2">
                      <span>Return Flight: {activeBooking.returnFlight?.flight_number}</span>
                      <span class="text-xs text-slate-500 font-normal">({activeBooking.returnFlight?.origin} → {activeBooking.returnFlight?.destination})</span>
                    </h2>
                    {#if activeBooking.returnFlight?.departure_time}
                      <div class="text-xs font-mono text-slate-500 dark:text-slate-400 mt-0.5">
                        Departure: {formatFlightDate(activeBooking.returnFlight.departure_time)} &bull; {formatFlightTime(activeBooking.returnFlight.departure_time)}
                      </div>
                    {/if}
                  </div>
                  <span class="text-xs text-emerald-600 dark:text-emerald-400 font-mono font-bold">
                    {activeBooking.returnSeats.length} {activeBooking.returnSeats.length === 1 ? 'Ticket' : 'Tickets'}
                  </span>
                </div>

                <div class="space-y-4">
                  {#each returnPassengers as passenger, idx}
                    {@const seat = activeBooking.returnSeats[idx]}
                    <div class="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800 space-y-3">
                      <div class="flex items-center justify-between">
                        <div class="font-bold text-xs uppercase font-mono text-slate-800 dark:text-slate-200 flex items-center gap-2">
                          <span class="w-5 h-5 rounded bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-[11px] flex items-center justify-center font-bold font-mono">
                            {idx + 1}
                          </span>
                          <span>Return Passenger {idx + 1}</span>
                        </div>
                        {#if seat}
                          <div class="flex items-center gap-2 font-mono text-xs">
                            <span class="font-bold text-slate-900 dark:text-white bg-slate-200 dark:bg-slate-700 px-2 py-0.5 rounded">
                              Seat {seat.seat_number}
                            </span>
                            <span class="text-slate-600 dark:text-slate-400 font-medium">
                              {seat.cabin_class} &middot; ${parseFloat(seat.final_price?.toString() || '185').toFixed(2)}
                            </span>
                          </div>
                        {/if}
                      </div>

                      <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div>
                          <label for={`ret-fname-${idx}`} class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                            First Name
                          </label>
                          <input
                            id={`ret-fname-${idx}`}
                            type="text"
                            bind:value={passenger.firstName}
                            placeholder="e.g. John"
                            class="w-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                            required
                          />
                        </div>
                        <div>
                          <label for={`ret-lname-${idx}`} class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                            Last Name
                          </label>
                          <input
                            id={`ret-lname-${idx}`}
                            type="text"
                            bind:value={passenger.lastName}
                            placeholder="e.g. Doe"
                            class="w-full bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans"
                            required
                          />
                        </div>
                      </div>
                    </div>
                  {/each}
                </div>
              </div>
            {/if}

            <!-- Confirmation & Contact Details -->
            <div class="pt-4 border-t border-slate-200 dark:border-slate-800 space-y-4">
              <div>
                <label for="email" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1 font-sans">
                  Confirmation & PDF Boarding Passes Delivery Email
                </label>
                <input
                  id="email"
                  type="email"
                  bind:value={email}
                  class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                  required
                />
              </div>

              <!-- Ticket Issuance Method -->
              <div class="space-y-2">
                <div class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 font-sans">
                  Ticket Issuance Mode
                </div>
                <div class="grid grid-cols-2 gap-3">
                  <button
                    type="button"
                    onclick={() => (isAsyncMode = false)}
                    class="p-3.5 text-left rounded-xl border transition-all cursor-pointer {!isAsyncMode ? 'border-2 border-slate-900 dark:border-slate-300 bg-slate-100 dark:bg-slate-800' : 'border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900'}"
                  >
                    <div class="font-bold text-xs font-mono uppercase text-slate-900 dark:text-white">Instant E-Ticket</div>
                    <div class="text-[11px] text-slate-500 mt-1 font-sans">Direct synchronous database commit with instant boarding pass PDF</div>
                  </button>

                  <button
                    type="button"
                    onclick={() => (isAsyncMode = true)}
                    class="p-3.5 text-left rounded-xl border transition-all cursor-pointer {isAsyncMode ? 'border-2 border-slate-900 dark:border-slate-300 bg-slate-100 dark:bg-slate-800' : 'border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900'}"
                  >
                    <div class="font-bold text-xs font-mono uppercase text-slate-900 dark:text-white">Stream Queue Dispatch</div>
                    <div class="text-[11px] text-slate-500 mt-1 font-sans">Redis Stream asynchronous 202 ingestion with background processing</div>
                  </button>
                </div>
              </div>
            </div>
          </div>
        {/if}
      </div>

      <!-- Ticket Summary & Purchase Action Sidebar -->
      <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 sm:p-7 space-y-5 shadow-sm h-fit">
        <h2 class="text-sm font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono border-b border-slate-200 dark:border-slate-800 pb-2">
          Reservation Summary
        </h2>

        <div class="space-y-4 font-mono text-xs">
          <!-- Outbound Flight Breakdown -->
          {#if activeBooking.outboundFlight}
            <div class="space-y-1.5">
              <div class="text-[11px] font-bold uppercase text-slate-500">Outbound Flight:</div>
              <div class="flex justify-between font-bold text-slate-900 dark:text-white">
                <span>{activeBooking.outboundFlight.flight_number}</span>
                <span>{activeBooking.outboundFlight.origin} → {activeBooking.outboundFlight.destination}</span>
              </div>
              {#if activeBooking.outboundFlight.departure_time}
                <div class="text-[11px] text-slate-500">
                  {formatFlightDate(activeBooking.outboundFlight.departure_time)}
                </div>
              {/if}
              {#each activeBooking.outboundSeats as s, i}
                <div class="flex justify-between items-center text-[11px] text-slate-600 dark:text-slate-400 pl-2">
                  <span>Seat {s.seat_number} ({s.cabin_class}) {outboundPassengers[i]?.firstName ? `&bull; ${outboundPassengers[i].firstName}` : ''}</span>
                  <span class="font-bold text-slate-900 dark:text-white">${parseFloat(s.final_price?.toString() || '185').toFixed(2)}</span>
                </div>
              {/each}
            </div>
          {/if}

          <!-- Return Flight Breakdown (if round trip) -->
          {#if activeBooking.returnFlight}
            <div class="space-y-1.5 pt-2 border-t border-slate-200 dark:border-slate-800">
              <div class="text-[11px] font-bold uppercase text-slate-500">Return Flight:</div>
              <div class="flex justify-between font-bold text-slate-900 dark:text-white">
                <span>{activeBooking.returnFlight.flight_number}</span>
                <span>{activeBooking.returnFlight.origin} → {activeBooking.returnFlight.destination}</span>
              </div>
              {#if activeBooking.returnFlight.departure_time}
                <div class="text-[11px] text-slate-500">
                  {formatFlightDate(activeBooking.returnFlight.departure_time)}
                </div>
              {/if}
              {#each activeBooking.returnSeats as s, i}
                <div class="flex justify-between items-center text-[11px] text-slate-600 dark:text-slate-400 pl-2">
                  <span>Seat {s.seat_number} ({s.cabin_class}) {returnPassengers[i]?.firstName ? `&bull; ${returnPassengers[i].firstName}` : ''}</span>
                  <span class="font-bold text-slate-900 dark:text-white">${parseFloat(s.final_price?.toString() || '185').toFixed(2)}</span>
                </div>
              {/each}
            </div>
          {/if}

          <!-- Total Fare -->
          <div class="flex justify-between pt-3 border-t border-slate-200 dark:border-slate-800 text-sm">
            <span class="font-bold">Total Fare:</span>
            <span class="font-bold text-emerald-600 dark:text-emerald-400 text-base">
              ${activeBooking.totalHoldPrice.toFixed(2)}
            </span>
          </div>
        </div>

        {#if !auth.isAuthenticated}
          <div class="p-3 bg-amber-100 dark:bg-amber-900 border border-amber-300 dark:border-amber-700 text-amber-900 dark:text-amber-100 text-xs rounded-xl font-medium">
            Sign in or create an account on the left to activate checkout.
          </div>
        {/if}

        <button
          type="button"
          disabled={isSubmitting || activeBooking.selectedSeats.length === 0 || !auth.isAuthenticated}
          onclick={handleCheckout}
          class="w-full bg-emerald-600 hover:bg-emerald-500 text-white font-bold uppercase text-xs tracking-wider py-3.5 rounded-xl shadow-sm transition-all disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
        >
          {#if isSubmitting}
            Processing Reservation...
          {:else if !auth.isAuthenticated}
            Sign In Required to Purchase
          {:else}
            Purchase {activeBooking.selectedSeats.length} {activeBooking.selectedSeats.length === 1 ? 'Ticket' : 'Tickets'} &middot; ${activeBooking.totalHoldPrice.toFixed(2)}
          {/if}
        </button>

        {#if pendingEventId}
          <div class="text-[11px] font-mono text-slate-500 text-center">
            Stream Event ID: {pendingEventId}
          </div>
        {/if}
      </div>
    </div>
  {/if}
</div>
