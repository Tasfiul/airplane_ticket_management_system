<script lang="ts">
  import { onMount } from 'svelte';
  import { bookingsApi } from '../lib/api/bookings';
  import { router } from '../lib/router/router.svelte';
  import { activeBooking } from '../lib/state/booking.svelte';
  import { auth } from '../lib/state/auth.svelte';
  import type { BookingResponse } from '../lib/types/booking';
  import CancelConfirmModal from '../lib/components/common/CancelConfirmModal.svelte';

  let bookingCode = $state('BK-8C9ADDD7');
  let lastName = $state('');
  let booking = $state<BookingResponse | null>(null);
  let isLoading = $state(false);
  let lookupError = $state<string | null>(null);
  let isCancelling = $state(false);
  let cancelMessage = $state<string | null>(null);
  let showCancelModal = $state(false);
  let cancelModalError = $state<string | null>(null);

  let cancelSeatsSummary = $derived.by(() => {
    if (!booking) return '';
    const tickets = booking.tickets || [];
    if (tickets.length === 0) return 'No seats attached';
    const seatNames = tickets.map((t) => t.seat_number || `#${t.ticket_id}`).join(', ');
    return `${seatNames} (${tickets.length} ${tickets.length === 1 ? 'ticket' : 'tickets'})`;
  });

  onMount(() => {
    if (!auth.isAdmin) return;
    const q = router.getQueryParams();
    if (q.pnr || q.code) {
      bookingCode = (q.pnr || q.code).toUpperCase();
      handleLookup();
    }
  });

  async function handleLookup() {
    if (!auth.isAdmin || !bookingCode.trim()) return;

    isLoading = true;
    lookupError = null;
    cancelMessage = null;

    try {
      booking = await bookingsApi.lookupBooking({
        booking_code: bookingCode.trim().toUpperCase(),
        last_name: lastName.trim() || undefined,
      });
    } catch (err: any) {
      lookupError = err.message || 'Booking not found with provided code';
      booking = null;
    } finally {
      isLoading = false;
    }
  }

  function openCancelModal() {
    if (!booking) return;
    cancelModalError = null;
    showCancelModal = true;
  }

  function closeCancelModal() {
    if (isCancelling) return;
    showCancelModal = false;
    cancelModalError = null;
  }

  async function confirmCancel() {
    if (!auth.isAdmin || !booking) return;
    const targetId = booking.booking_id;
    const targetCode = booking.booking_code;
    const targetLastName = lastName.trim() || undefined;

    isCancelling = true;
    cancelModalError = null;
    try {
      await bookingsApi.cancelBooking(targetId);
      activeBooking.markBookingCancelled(targetId);
      cancelMessage = 'Booking cancelled successfully. Your seat reservation has been released.';
      booking = {
        ...booking,
        status: 'CANCELLED',
        tickets: (booking.tickets || []).map((t) => ({ ...t, status: 'CANCELLED' })),
      };
      showCancelModal = false;
      isCancelling = false;

      try {
        booking = await bookingsApi.lookupBooking({
          booking_code: targetCode,
          last_name: targetLastName,
        });
      } catch {
        // Keep updated state if background refresh fails transiently
      }
    } catch (err: any) {
      cancelModalError = err.message || 'Failed to cancel booking';
    } finally {
      isCancelling = false;
    }
  }
</script>

<div class="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
  <!-- PNR Search Bar -->
  <section class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-6 sm:p-8 shadow-sm">
    <div class="border-b border-slate-200 dark:border-slate-800 pb-3 mb-6">
      <h1 class="text-xl font-bold uppercase tracking-wide text-slate-900 dark:text-white font-mono">
        Passenger Booking Lookup (PNR)
      </h1>
      <p class="text-xs text-slate-500 mt-1">
        Enter your booking reference code to view flight itinerary, manage passenger details, or download boarding passes
      </p>
    </div>

    <form onsubmit={(e) => { e.preventDefault(); handleLookup(); }} class="grid grid-cols-1 sm:grid-cols-3 gap-4">
      <div>
        <label for="pnr-input" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
          Booking Reference (PNR)
        </label>
        <input
          id="pnr-input"
          type="text"
          bind:value={bookingCode}
          placeholder="e.g. BK-8C9ADDD7"
          class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded px-3 py-2 text-sm font-mono uppercase focus:outline-none focus:ring-2 focus:ring-slate-400"
          required
        />
      </div>

      <div>
        <label for="lname-input" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
          Passenger Last Name (Optional)
        </label>
        <input
          id="lname-input"
          type="text"
          bind:value={lastName}
          placeholder="e.g. Traveler"
          class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-slate-400"
        />
      </div>

      <div class="flex items-end">
        <button
          type="submit"
          disabled={isLoading}
          class="w-full bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-sm py-2 px-4 rounded transition-colors disabled:opacity-50"
        >
          {isLoading ? 'Locating...' : 'Lookup Ticket'}
        </button>
      </div>
    </form>

    {#if lookupError}
      <div class="mt-4 p-3 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded">
        {lookupError}
      </div>
    {/if}

    {#if cancelMessage}
      <div class="mt-4 p-3 bg-emerald-100 dark:bg-emerald-900 border border-emerald-300 dark:border-emerald-700 text-emerald-900 dark:text-emerald-100 text-xs font-semibold rounded flex items-center justify-between gap-3">
        <span>{cancelMessage}</span>
        <button
          type="button"
          onclick={() => (cancelMessage = null)}
          class="text-emerald-800 dark:text-emerald-200 hover:underline font-mono uppercase text-[11px] font-bold cursor-pointer"
        >
          Dismiss
        </button>
      </div>
    {/if}
  </section>

  <!-- Physical Boarding Pass Card Result -->
  {#if booking}
    <div class="bg-white dark:bg-slate-900 border-2 border-slate-900 dark:border-slate-700 rounded-md overflow-hidden shadow-lg">
      <!-- Boarding Pass Header Strip -->
      <div class="bg-slate-900 text-white px-6 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <span class="w-3 h-3 bg-emerald-400 rounded-sm"></span>
          <span class="font-mono font-bold tracking-widest text-sm uppercase">SkyPal Boarding Manifest</span>
        </div>
        <div class="flex items-center gap-4">
          <span class="font-mono text-xs text-slate-400">PNR: <strong class="text-white text-sm">{booking.booking_code}</strong></span>
          <span class="text-xs uppercase font-bold px-2 py-0.5 rounded {booking.status === 'CONFIRMED' || booking.status === 'PAID' ? 'bg-emerald-500 text-slate-950' : booking.status === 'PENDING' ? 'bg-amber-500 text-slate-950' : 'bg-red-500 text-white'}">
            {booking.status}
          </span>
        </div>
      </div>

      <!-- Ticket Details Body -->
      <div class="p-6 sm:p-8 space-y-6">
        {#each booking.tickets || [] as ticket}
          <div class="space-y-4 border-b border-slate-200 dark:border-slate-800 pb-6">
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-6 font-mono text-sm">
              <div>
                <div class="text-[11px] uppercase text-slate-400 font-bold">Passenger</div>
                <div class="font-bold text-slate-900 dark:text-white mt-1">{ticket.passenger_name}</div>
              </div>
              <div>
                <div class="text-[11px] uppercase text-slate-400 font-bold">Seat Number</div>
                <div class="font-bold text-emerald-600 dark:text-emerald-400 mt-1">{ticket.seat_number || 'Confirmed'}</div>
              </div>
              <div>
                <div class="text-[11px] uppercase text-slate-400 font-bold">Cabin Class</div>
                <div class="font-bold text-slate-900 dark:text-white mt-1">{ticket.cabin_class || 'Standard'}</div>
              </div>
              <div>
                <div class="text-[11px] uppercase text-slate-400 font-bold">Fare Paid</div>
                <div class="font-bold text-slate-900 dark:text-white mt-1">${parseFloat((ticket.price || ticket.price_paid || 185).toString()).toFixed(2)}</div>
              </div>
            </div>

            <!-- Ticket Vault Action -->
            <div class="flex flex-wrap items-center justify-between gap-4 pt-1">
              <div class="text-xs text-slate-500 font-mono">
                Ticket ID: {ticket.ticket_code || ticket.ticket_id}
                {#if booking.status === 'CANCELLED' || ticket.status === 'CANCELLED'}
                  <span class="ml-2 text-red-600 dark:text-red-400 font-bold uppercase">[Cancelled]</span>
                {/if}
              </div>

              <a
                href={bookingsApi.getTicketPdfUrl(ticket.ticket_id)}
                target="_blank"
                rel="noreferrer"
                class="bg-slate-900 dark:bg-white text-white dark:text-slate-950 hover:bg-slate-800 dark:hover:bg-slate-100 font-bold uppercase text-xs px-4 py-2 rounded transition-colors inline-block"
              >
                Download Boarding Pass (PDF)
              </a>
            </div>
          </div>
        {/each}

        {#if booking.status === 'CONFIRMED' || booking.status === 'PAID' || booking.status === 'PENDING'}
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-1">
            <p class="text-xs text-slate-500 font-mono">
              Need to release these seats? Cancelling voids all tickets on {booking.booking_code}.
            </p>
            <button
              type="button"
              disabled={isCancelling}
              onclick={openCancelModal}
              class="bg-red-600 hover:bg-red-700 text-white font-bold uppercase text-xs px-4 py-2 rounded transition-colors disabled:opacity-50 cursor-pointer self-start sm:self-auto"
            >
              Cancel Booking
            </button>
          </div>
        {/if}
      </div>
    </div>
  {/if}
</div>

<CancelConfirmModal
  open={showCancelModal}
  bookingCode={booking?.booking_code || ''}
  seatsSummary={cancelSeatsSummary}
  isSubmitting={isCancelling}
  errorMessage={cancelModalError}
  onConfirm={confirmCancel}
  onClose={closeCancelModal}
/>
