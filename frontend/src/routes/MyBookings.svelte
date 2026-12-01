<script lang="ts">
  import { onMount } from 'svelte';
  import { bookingsApi } from '../lib/api/bookings';
  import type { BookingResponse } from '../lib/types/booking';
  import { auth } from '../lib/state/auth.svelte';
  import { activeBooking } from '../lib/state/booking.svelte';
  import CancelConfirmModal from '../lib/components/common/CancelConfirmModal.svelte';

  let bookings = $state<BookingResponse[]>([]);
  let isLoading = $state(true);
  let errorMsg = $state<string | null>(null);

  let cancelTarget = $state<BookingResponse | null>(null);
  let isCancelling = $state(false);
  let cancelError = $state<string | null>(null);
  let cancelSuccess = $state<string | null>(null);
  let refreshSeq = 0;

  let cancelSeatsSummary = $derived.by(() => {
    if (!cancelTarget) return '';
    const tickets = cancelTarget.tickets || [];
    if (tickets.length === 0) return 'No seats attached';
    const seatNames = tickets.map((t) => t.seat_number || `#${t.ticket_id}`).join(', ');
    return `${seatNames} (${tickets.length} ${tickets.length === 1 ? 'ticket' : 'tickets'})`;
  });

  onMount(async () => {
    if (!auth.isAuthenticated) {
      isLoading = false;
      return;
    }

    try {
      bookings = await bookingsApi.getCustomerBookings();
    } catch (err: any) {
      errorMsg = err.message || 'Failed to retrieve bookings';
    } finally {
      isLoading = false;
    }
  });

  function openCancelModal(booking: BookingResponse) {
    cancelTarget = booking;
    cancelError = null;
  }

  function closeCancelModal() {
    if (isCancelling) return;
    cancelTarget = null;
    cancelError = null;
  }

  async function confirmCancel() {
    if (!cancelTarget) return;
    const targetId = cancelTarget.booking_id;
    const targetCode = cancelTarget.booking_code;
    isCancelling = true;
    cancelError = null;
    cancelSuccess = null;

    try {
      await bookingsApi.cancelBooking(targetId);
      activeBooking.markBookingCancelled(targetId);
      bookings = bookings.map((b) =>
        b.booking_id === targetId
          ? {
              ...b,
              status: 'CANCELLED',
              tickets: (b.tickets || []).map((t) => ({ ...t, status: 'CANCELLED' })),
            }
          : b
      );
      cancelTarget = null;
      isCancelling = false;
      cancelSuccess = `Booking ${targetCode} has been cancelled and its seat reservation(s) have been released.`;

      const seq = ++refreshSeq;
      try {
        const fresh = await bookingsApi.getCustomerBookings();
        if (seq === refreshSeq) {
          bookings = fresh;
        }
      } catch {
        // Keep updated state if background refresh fails transiently
      }
    } catch (err: any) {
      if (err?.status === 401) {
        cancelTarget = null;
        cancelError = null;
      } else {
        cancelError = err.message || 'Failed to cancel booking';
      }
    } finally {
      isCancelling = false;
    }
  }
</script>

<div class="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
  <div class="border-b border-slate-200 dark:border-slate-800 pb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div>
      <h1 class="text-xl font-bold uppercase tracking-wide text-slate-900 dark:text-white font-mono">
        My Bookings & Travel History
      </h1>
      <p class="text-xs text-slate-500 mt-1 font-mono">
        {auth.isAuthenticated ? `Account: ${auth.customer?.email} (${auth.customer?.first_name} ${auth.customer?.last_name})` : 'Guest Session'}
      </p>
    </div>

    {#if auth.isAuthenticated}
      <a
        href="/routes"
        class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-4 py-2 rounded transition-colors inline-block text-center self-start sm:self-auto"
      >
        Book New Flight
      </a>
    {/if}
  </div>

  {#if !auth.isAuthenticated}
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-10 text-center space-y-4 shadow-sm">
      <div class="inline-block px-2.5 py-1 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-xs uppercase font-bold rounded">
        Authentication Required
      </div>
      <h2 class="text-lg font-bold uppercase font-mono text-slate-900 dark:text-white">
        Sign In to View Your Reservations
      </h2>
      <p class="text-xs text-slate-500 max-w-md mx-auto">
        Your booking history and electronic boarding passes are linked to your registered SkyPal traveler profile.
      </p>
      <div class="pt-2 flex justify-center gap-3">
        <a
          href="/login"
          class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
        >
          Sign In Now
        </a>
        <a
          href="/routes"
          class="bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors"
        >
          Explore Flights
        </a>
      </div>
    </div>
  {:else if errorMsg}
    <div class="p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded">
      {errorMsg}
    </div>
  {:else if isLoading}
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-12 text-center text-sm font-mono text-slate-500">
      Loading your passenger itineraries and boarding passes...
    </div>
  {:else if bookings.length === 0}
    <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-12 text-center space-y-3">
      <p class="text-slate-700 dark:text-slate-300 text-sm font-bold uppercase font-mono">No Bookings Found</p>
      <p class="text-xs text-slate-500">You haven't purchased any tickets yet under this account.</p>
      <div class="pt-2">
        <a
          href="/routes"
          class="inline-block bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-4 py-2 rounded transition-colors"
        >
          Explore Scheduled Routes
        </a>
      </div>
    </div>
  {:else}
    {#if cancelSuccess}
      <div class="p-3 bg-emerald-100 dark:bg-emerald-900 border border-emerald-300 dark:border-emerald-700 text-emerald-900 dark:text-emerald-100 text-xs font-semibold rounded flex items-center justify-between gap-3">
        <span>{cancelSuccess}</span>
        <button
          type="button"
          onclick={() => (cancelSuccess = null)}
          class="text-emerald-800 dark:text-emerald-200 hover:underline font-mono uppercase text-[11px] font-bold cursor-pointer"
        >
          Dismiss
        </button>
      </div>
    {/if}

    <div class="space-y-4">
      {#each bookings as b}
        <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-6 shadow-sm space-y-4">
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-200 dark:border-slate-800 pb-3">
            <div class="flex items-center gap-3">
              <span class="font-mono font-bold text-sm bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white px-2.5 py-0.5 rounded">
                {b.booking_code}
              </span>
              <span class="text-xs uppercase font-bold px-2 py-0.5 rounded font-mono {b.status === 'CONFIRMED' || b.status === 'PAID' ? 'bg-emerald-700 text-white' : b.status === 'PENDING' ? 'bg-amber-500 text-slate-950' : 'bg-red-700 text-white'}">
                {b.status}
              </span>
            </div>

            <div class="flex items-center gap-3">
              <div class="font-mono text-xs text-slate-500">
                Booked: {new Date(b.created_at).toLocaleDateString()}
              </div>

              {#if b.status === 'CONFIRMED' || b.status === 'PAID' || b.status === 'PENDING'}
                <button
                  type="button"
                  onclick={() => openCancelModal(b)}
                  class="bg-red-600 hover:bg-red-700 text-white font-bold uppercase text-xs px-3 py-1.5 rounded transition-colors cursor-pointer"
                >
                  Cancel Booking
                </button>
              {/if}
            </div>
          </div>

          {#each b.tickets || [] as ticket}
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4 font-mono text-xs">
              <div>
                <span class="font-bold text-slate-900 dark:text-white">Passenger: {ticket.passenger_name}</span>
                <span class="text-slate-400 mx-2">|</span>
                <span class="text-emerald-600 dark:text-emerald-400 font-bold">Seat {ticket.seat_number || 'Confirmed'}</span>
                <span class="text-slate-400 mx-2">|</span>
                <span>{ticket.cabin_class || 'Standard'}</span>
                {#if b.status === 'CANCELLED' || ticket.status === 'CANCELLED'}
                  <span class="text-slate-400 mx-2">|</span>
                  <span class="text-red-600 dark:text-red-400 font-bold uppercase">Cancelled</span>
                {/if}
              </div>

              <div class="flex items-center gap-3">
                <a
                  href={bookingsApi.getTicketPdfUrl(ticket.ticket_id)}
                  target="_blank"
                  rel="noreferrer"
                  class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-xs px-3 py-1.5 rounded transition-colors inline-block"
                >
                  PDF Boarding Pass
                </a>
              </div>
            </div>
          {/each}
        </div>
      {/each}
    </div>
  {/if}
</div>

<CancelConfirmModal
  open={auth.isAuthenticated && cancelTarget !== null}
  bookingCode={cancelTarget?.booking_code || ''}
  seatsSummary={cancelSeatsSummary}
  isSubmitting={isCancelling}
  errorMessage={cancelError}
  onConfirm={confirmCancel}
  onClose={closeCancelModal}
/>
