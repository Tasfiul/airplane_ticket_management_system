<script lang="ts">
  import { onMount } from 'svelte';
  import { activeBooking } from '../lib/state/booking.svelte';
  import { bookingsApi } from '../lib/api/bookings';
  import { router } from '../lib/router/router.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import type { BookingResponse } from '../lib/types/booking';

  let booking = $state<BookingResponse | null>(activeBooking.latestConfirmedBooking);
  let isLoading = $state(false);
  let errorMsg = $state<string | null>(null);

  onMount(async () => {
    if (!booking) {
      const q = router.getQueryParams();
      const pnr = q.pnr || q.code;
      if (pnr) {
        isLoading = true;
        try {
          booking = await bookingsApi.lookupBooking({ booking_code: pnr });
        } catch (e: any) {
          errorMsg = e.message || 'Unable to locate confirmed booking details.';
        } finally {
          isLoading = false;
        }
      }
    }
  });
</script>

<div class="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
  {#if isLoading}
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-12 text-center font-mono text-sm text-slate-500">
      Retrieving confirmed reservation from database...
    </div>
  {:else if errorMsg}
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-8 text-center space-y-4">
      <div class="text-xs font-mono font-bold uppercase text-red-600 dark:text-red-400">
        Booking Notice
      </div>
      <p class="text-sm text-slate-700 dark:text-slate-300 font-medium">
        {errorMsg}
      </p>
      <div class="pt-2 flex justify-center gap-4">
        {#if auth.isAdmin}
          <a
            href="/pnr"
            class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
          >
            PNR Lookup
          </a>
        {:else}
          <a
            href="/my-bookings"
            class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
          >
            My Trips
          </a>
        {/if}
        <a
          href="/routes"
          class="bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
        >
          Explore Routes
        </a>
      </div>
    </div>
  {:else if booking}
    <!-- Boarding Pass Style Confirmation Card -->
    <div class="bg-white dark:bg-slate-900 border-2 border-slate-900 dark:border-slate-700 rounded-md overflow-hidden shadow-lg space-y-0">
      <!-- Dark Top Bar with PNR -->
      <div class="bg-slate-900 text-white px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <span class="w-3 h-3 bg-emerald-400 rounded-sm"></span>
          <span class="font-mono font-bold tracking-widest text-sm uppercase">SkyPal Booking Confirmed</span>
        </div>
        <div class="flex items-center gap-3">
          <span class="font-mono text-xs text-slate-400">PNR Reference:</span>
          <span class="font-mono text-base font-bold bg-slate-800 text-emerald-400 px-2 py-0.5 rounded">
            {booking.booking_code}
          </span>
        </div>
      </div>

      <!-- Ticket & Manifest Breakdown -->
      <div class="p-6 sm:p-8 space-y-6">
        <div class="text-xs text-slate-500 font-mono">
          Electronic Ticket Issued &middot; Confirmed Passenger Reservation
        </div>

        <div class="border-t border-b border-slate-200 dark:border-slate-800 py-4 font-mono text-xs space-y-4">
          <div class="text-[11px] font-bold uppercase tracking-wider text-slate-400">
            Issued Electronic Tickets ({booking.tickets?.length || 0}):
          </div>

          {#each booking.tickets || [] as t, idx}
            <div class="p-4 bg-slate-50 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800 space-y-3">
              <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-200 dark:border-slate-800">
                <div class="flex items-center gap-2">
                  <span class="w-5 h-5 rounded-full bg-sky-600 text-white text-[11px] flex items-center justify-center font-bold">
                    {idx + 1}
                  </span>
                  <span class="font-bold text-slate-900 dark:text-white text-sm">
                    {t.passenger_name}
                  </span>
                  <span class="text-slate-400 text-xs">
                    (Ticket #{t.ticket_id})
                  </span>
                </div>
                <a
                  href={bookingsApi.getTicketPdfUrl(t.ticket_id)}
                  target="_blank"
                  rel="noreferrer"
                  class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-xs px-3.5 py-1.5 rounded-lg transition-colors inline-flex items-center gap-1.5 self-start sm:self-auto shadow-sm"
                >
                  <span>Download Boarding Pass (PDF)</span>
                  <span>&darr;</span>
                </a>
              </div>

              <div class="grid grid-cols-2 sm:grid-cols-4 gap-4">
                <div>
                  <span class="text-slate-400 block text-[11px] uppercase">Passenger</span>
                  <span class="font-bold text-slate-900 dark:text-white text-xs">{t.passenger_name}</span>
                </div>
                <div>
                  <span class="text-slate-400 block text-[11px] uppercase">Seat Assigned</span>
                  <span class="font-bold text-emerald-600 dark:text-emerald-400 text-xs">Seat {t.seat_number || 'Confirmed'}</span>
                </div>
                <div>
                  <span class="text-slate-400 block text-[11px] uppercase">Cabin Class</span>
                  <span class="font-bold text-slate-900 dark:text-white text-xs">{t.cabin_class || 'Standard'}</span>
                </div>
                <div>
                  <span class="text-slate-400 block text-[11px] uppercase">Fare Paid</span>
                  <span class="font-bold text-slate-900 dark:text-white text-xs">${parseFloat((t.price || t.price_paid || 185).toString()).toFixed(2)}</span>
                </div>
              </div>
            </div>
          {/each}

          <div class="flex justify-between items-center pt-2 font-mono text-sm">
            <span class="font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400">Total Transaction Amount</span>
            <span class="font-bold text-emerald-600 dark:text-emerald-400 text-base">
              ${parseFloat((booking.total_amount || booking.total_price || 185).toString()).toFixed(2)}
            </span>
          </div>
        </div>

        <!-- Action Controls -->
        <div class="flex flex-col sm:flex-row items-center justify-between gap-4 pt-2">
          <div class="flex items-center gap-3 w-full sm:w-auto">
            {#if auth.isAdmin}
              <a
                href={`/pnr?pnr=${booking.booking_code}`}
                class="w-full sm:w-auto bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-xs px-5 py-2.5 rounded-xl transition-colors inline-block text-center shadow-sm"
              >
                Manage Booking (PNR)
              </a>
            {:else}
              <a
                href="/my-bookings"
                class="w-full sm:w-auto bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-xs px-5 py-2.5 rounded-xl transition-colors inline-block text-center shadow-sm"
              >
                My Trips
              </a>
            {/if}

            <a
              href="/routes"
              class="w-full sm:w-auto bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-700 font-bold uppercase text-xs px-4 py-2.5 rounded-xl transition-colors text-center"
            >
              Book Another Flight
            </a>
          </div>
        </div>
      </div>
    </div>
  {:else}
    <!-- No Active or Queried Confirmation -->
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-10 text-center space-y-4 shadow-sm">
      <div class="inline-block px-2.5 py-1 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-xs uppercase font-bold rounded">
        Booking Vault
      </div>
      <h2 class="text-lg font-bold uppercase font-mono text-slate-900 dark:text-white">
        No Active Booking Receipt Found
      </h2>
      <p class="text-xs text-slate-500 max-w-md mx-auto">
        {#if auth.isAdmin}
          Enter a booking reference code in PNR Lookup to retrieve the flight itinerary and MinIO PDF boarding pass.
        {:else}
          Visit My Trips to view your confirmed itineraries and download MinIO PDF boarding passes, or search for upcoming flights.
        {/if}
      </p>
      <div class="pt-3 flex justify-center gap-3">
        {#if auth.isAdmin}
          <a
            href="/pnr"
            class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
          >
            Go to PNR Lookup
          </a>
        {:else}
          <a
            href="/my-bookings"
            class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
          >
            My Trips
          </a>
        {/if}
        <a
          href="/routes"
          class="bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
        >
          Search Flights
        </a>
      </div>
    </div>
  {/if}
</div>
