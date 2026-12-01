<script lang="ts">
  import { tick } from 'svelte';
  import { auth } from '../../state/auth.svelte';
  import { assistantState } from '../../state/assistant.svelte';
  import { bookingsApi } from '../../api/bookings';
  import { router } from '../../router/router.svelte';

  let inputMessage = $state('');
  let feedContainer = $state<HTMLDivElement | null>(null);

  const starterPrompts = [
    'Search JFK to LAX tomorrow in Economy',
    'Book 1 Economy window seat from JFK to LAX tomorrow',
    'Show my recent bookings and PNR codes',
  ];

  $effect(() => {
    if (assistantState.isOpen && auth.isAuthenticated) {
      assistantState.hydrateIfNeeded();
    }
  });

  $effect(() => {
    const count = assistantState.messages.length;
    const hasPending = !!assistantState.pendingPurchase;
    const hasConfirmed = !!assistantState.confirmedBooking;
    if (assistantState.isOpen && (count >= 0 || hasPending || hasConfirmed)) {
      tick().then(() => {
        if (feedContainer) {
          feedContainer.scrollTop = feedContainer.scrollHeight;
        }
      });
    }
  });

  function formatCountdown(seconds: number): string {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  function formatDateTimeUtc(isoString: string): string {
    const dt = new Date(isoString);
    if (isNaN(dt.getTime())) return isoString;
    return dt.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'UTC',
    }) + ' UTC';
  }

  function handleKeydown(e: KeyboardEvent) {
    if (assistantState.isOpen && e.key === 'Escape') {
      assistantState.close();
    }
  }

  function handleBackdropClick(e: MouseEvent) {
    if (e.target === e.currentTarget) {
      assistantState.close();
    }
  }

  async function handleSubmit(e: Event) {
    e.preventDefault();
    if (!inputMessage.trim() || assistantState.isSending) return;
    const text = inputMessage;
    inputMessage = '';
    const ok = await assistantState.sendMessage(text);
    if (!ok && !inputMessage) {
      inputMessage = text;
    }
  }

  function applyStarterPrompt(prompt: string) {
    inputMessage = prompt;
  }

  function openLoginFromDrawer() {
    const target = `${router.currentPath}${router.currentSearch || ''}`;
    assistantState.close();
    router.navigate(`/login?redirect=${encodeURIComponent(target)}`);
  }

  function navigateFromDrawer(path: string) {
    assistantState.close();
    router.navigate(path);
  }
</script>

<svelte:window onkeydown={handleKeydown} />

{#if assistantState.isOpen}
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <div
    role="dialog"
    aria-modal="true"
    aria-labelledby="assistant-drawer-title"
    tabindex="-1"
    onclick={handleBackdropClick}
    data-chaos-ignore="true"
    class="fixed inset-0 z-50 flex justify-end bg-slate-950/75"
  >
    <aside class="w-full max-w-lg h-full bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col">
      <!-- Header -->
      <div class="bg-slate-900 text-white px-5 py-4 border-b border-slate-800 flex items-center justify-between gap-3 shrink-0">
        <div>
          <div class="flex items-center gap-2">
            <span class="w-2.5 h-2.5 rounded-sm bg-sky-500"></span>
            <h2 id="assistant-drawer-title" class="text-sm font-extrabold uppercase tracking-wider font-mono">
              SkyPal Booking Assistant
            </h2>
          </div>
          <p class="text-[11px] text-slate-400 font-mono mt-0.5">
            Gemini Tool Dispatch &middot; Redis Hold &middot; Two-Step Checkout
          </p>
        </div>

        <div class="flex items-center gap-2">
          {#if auth.isAuthenticated}
            <button
              type="button"
              onclick={() => assistantState.startNewSession()}
              class="text-[11px] font-mono font-bold uppercase px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition-colors cursor-pointer"
            >
              Reset
            </button>
          {/if}
          <button
            type="button"
            onclick={() => assistantState.close()}
            aria-label="Close Booking Assistant"
            class="text-xs font-mono font-bold uppercase px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition-colors cursor-pointer"
          >
            Close
          </button>
        </div>
      </div>

      {#if !auth.isAuthenticated}
        <!-- Unauthenticated Gate -->
        <div class="flex-1 p-6 flex flex-col justify-center">
          <div class="bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl p-6 space-y-4">
            <div class="inline-block px-2.5 py-1 rounded bg-slate-900 dark:bg-slate-800 text-sky-400 font-mono text-[11px] font-bold uppercase tracking-wider">
              Authentication Required
            </div>
            <h3 class="text-lg font-extrabold text-slate-900 dark:text-white font-sans">
              Sign in to book flights with the AI Assistant
            </h3>
            <p class="text-sm text-slate-600 dark:text-slate-400 leading-relaxed">
              Ticket reservations, Redis seat holds, and PNR boarding pass issuance are tied directly to your authenticated passenger account.
            </p>
            <div class="pt-2 flex items-center gap-3">
              <button
                type="button"
                onclick={openLoginFromDrawer}
                class="bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase text-xs tracking-wider px-5 py-2.5 rounded-lg transition-colors cursor-pointer"
              >
                Sign In to Continue
              </button>
              <button
                type="button"
                onclick={() => navigateFromDrawer('/register')}
                class="bg-slate-200 dark:bg-slate-800 hover:bg-slate-300 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs tracking-wider px-4 py-2.5 rounded-lg transition-colors cursor-pointer"
              >
                Register
              </button>
            </div>
          </div>
        </div>
      {:else}
        <!-- Authenticated Account Bar -->
        <div class="px-5 py-2.5 bg-slate-50 dark:bg-slate-950 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs font-mono shrink-0">
          <span class="text-slate-600 dark:text-slate-400 truncate">
            Passenger: <strong class="text-slate-900 dark:text-white">{auth.customer?.first_name} {auth.customer?.last_name}</strong>
          </span>
          {#if assistantState.pendingPurchase && assistantState.pendingPurchase.status === 'AWAITING_CONFIRMATION'}
            <span class="px-2 py-0.5 rounded bg-amber-500 text-slate-950 font-bold">
              HOLD {formatCountdown(assistantState.holdSecondsRemaining)}
            </span>
          {/if}
        </div>

        <!-- Scrollable Transcript & Cards -->
        <div bind:this={feedContainer} class="flex-1 overflow-y-auto p-5 space-y-4">
          {#if assistantState.messages.length === 0}
            <div class="bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
              <div class="space-y-1">
                <div class="text-[11px] font-mono font-bold uppercase tracking-wider text-sky-600 dark:text-sky-400">
                  Ready for Dispatch
                </div>
                <p class="text-sm text-slate-700 dark:text-slate-300 leading-relaxed">
                  Provide your route, travel date, cabin class, and passenger name(s). I will check live seat inventory, place a temporary Redis hold, and wait for your confirmation before issuing tickets.
                </p>
              </div>
              <div class="space-y-2">
                <div class="text-[11px] font-mono font-bold uppercase text-slate-500">
                  Sample Requests
                </div>
                <div class="flex flex-col gap-2">
                  {#each starterPrompts as prompt}
                    <button
                      type="button"
                      onclick={() => applyStarterPrompt(prompt)}
                      class="text-left text-xs px-3 py-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 hover:border-slate-400 dark:hover:border-slate-600 text-slate-700 dark:text-slate-300 font-medium transition-colors cursor-pointer"
                    >
                      {prompt}
                    </button>
                  {/each}
                </div>
              </div>
            </div>
          {/if}

          {#each assistantState.messages as msg}
            <div class="flex flex-col {msg.role === 'user' ? 'items-end' : 'items-start'}">
              <span class="text-[10px] font-mono font-bold uppercase tracking-wider text-slate-400 mb-1">
                {msg.role === 'user' ? 'You' : 'SkyPal Assistant'}
              </span>
              <div
                class="max-w-[90%] rounded-xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap {msg.role === 'user'
                  ? 'bg-sky-600 text-white'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-slate-100 border border-slate-200 dark:border-slate-700'}"
              >
                {msg.content}
              </div>
            </div>
          {/each}

          {#if assistantState.isSending}
            <div class="flex flex-col items-start">
              <span class="text-[10px] font-mono font-bold uppercase tracking-wider text-slate-400 mb-1">
                SkyPal Assistant
              </span>
              <div class="rounded-xl px-4 py-3 text-xs font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                Querying flight schedules &amp; seat inventory...
              </div>
            </div>
          {/if}

          <!-- Suggested Flights Compact Strip -->
          {#if assistantState.flightsSuggested.length > 0 && !assistantState.pendingPurchase}
            <div class="bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl p-4 space-y-2.5">
              <div class="text-[11px] font-mono font-bold uppercase tracking-wider text-slate-500">
                Discovered Flights ({assistantState.flightsSuggested.length})
              </div>
              <div class="space-y-2">
                {#each assistantState.flightsSuggested.slice(0, 4) as flight}
                  <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg p-3 flex items-center justify-between gap-3 text-xs">
                    <div class="space-y-0.5">
                      <div class="font-mono font-bold text-slate-900 dark:text-white">
                        {flight.flight_number} &middot; {flight.departure_airport || flight.origin} &rarr; {flight.arrival_airport || flight.destination}
                      </div>
                      <div class="font-mono text-[11px] text-slate-500">
                        {formatDateTimeUtc(flight.departure_time)} &middot; ID #{flight.flight_id}
                      </div>
                    </div>
                    <button
                      type="button"
                      onclick={() => navigateFromDrawer(`/flights/${flight.flight_id}/seats`)}
                      class="shrink-0 px-2.5 py-1.5 rounded bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-mono text-[11px] font-bold uppercase cursor-pointer"
                    >
                      Seat Map
                    </button>
                  </div>
                {/each}
              </div>
            </div>
          {/if}

          <!-- Pending Purchase Confirmation Card -->
          {#if assistantState.pendingPurchase && assistantState.pendingPurchase.status === 'AWAITING_CONFIRMATION'}
            {@const draft = assistantState.pendingPurchase}
            <div class="bg-white dark:bg-slate-950 border-2 border-slate-900 dark:border-slate-700 rounded-xl overflow-hidden shadow-md">
              <div class="bg-slate-900 text-white px-4 py-3 flex items-center justify-between gap-2">
                <span class="font-mono text-xs font-bold uppercase tracking-wider">
                  Hold Confirmation Summary
                </span>
                <span class="font-mono text-xs font-bold bg-amber-500 text-slate-950 px-2 py-0.5 rounded">
                  Expires {formatCountdown(assistantState.holdSecondsRemaining)}
                </span>
              </div>

              <div class="p-4 space-y-4 text-xs">
                {#each draft.legs as leg, legIdx}
                  <div class="space-y-2 {legIdx > 0 ? 'pt-3 border-t border-slate-200 dark:border-slate-800' : ''}">
                    <div class="flex items-center justify-between font-mono font-bold text-slate-900 dark:text-white">
                      <span>{leg.flight_number} &middot; {leg.departure_airport} &rarr; {leg.arrival_airport}</span>
                      <span class="text-slate-500">{formatDateTimeUtc(leg.departure_time)}</span>
                    </div>
                    <div class="space-y-1.5">
                      {#each leg.seats as seat}
                        <div class="flex items-center justify-between bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded px-3 py-2 font-mono">
                          <div>
                            <div class="font-bold text-slate-900 dark:text-white">{seat.passenger_name}</div>
                            <div class="text-[11px] text-slate-500">Seat {seat.seat_number} &middot; {seat.cabin_class}</div>
                          </div>
                          <div class="font-bold text-slate-900 dark:text-white">
                            ${Number(seat.price).toFixed(2)}
                          </div>
                        </div>
                      {/each}
                    </div>
                  </div>
                {/each}

                <div class="pt-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between font-mono text-sm">
                  <span class="font-bold uppercase text-slate-600 dark:text-slate-400">Total Authoritative Fare</span>
                  <span class="font-extrabold text-emerald-600 dark:text-emerald-400">
                    ${Number(draft.total_amount).toFixed(2)}
                  </span>
                </div>

                <div class="flex flex-col sm:flex-row gap-2 pt-1">
                  <button
                    type="button"
                    disabled={assistantState.isConfirming || assistantState.isCancellingHold || assistantState.holdSecondsRemaining <= 0}
                    onclick={() => assistantState.confirmPendingPurchase()}
                    class="flex-1 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-bold uppercase text-xs tracking-wider py-2.5 px-4 rounded-lg transition-colors cursor-pointer"
                  >
                    {assistantState.isConfirming ? 'Issuing Ticket...' : 'Confirm & Buy Ticket'}
                  </button>
                  <button
                    type="button"
                    disabled={assistantState.isConfirming || assistantState.isCancellingHold}
                    onclick={() => assistantState.cancelActiveHold()}
                    class="bg-slate-200 dark:bg-slate-800 hover:bg-slate-300 dark:hover:bg-slate-700 disabled:opacity-50 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs tracking-wider py-2.5 px-4 rounded-lg transition-colors cursor-pointer"
                  >
                    {assistantState.isCancellingHold ? 'Releasing...' : 'Release Hold'}
                  </button>
                </div>
              </div>
            </div>
          {/if}

          <!-- Confirmed Ticket Receipt Card -->
          {#if assistantState.confirmedBooking}
            {@const booking = assistantState.confirmedBooking}
            <div class="bg-white dark:bg-slate-950 border-2 border-emerald-600 rounded-xl overflow-hidden shadow-md">
              <div class="bg-emerald-600 text-white px-4 py-3 flex items-center justify-between">
                <span class="font-mono text-xs font-bold uppercase tracking-wider">
                  Ticket Issued
                </span>
                <span class="font-mono text-sm font-extrabold bg-slate-950 text-emerald-400 px-2 py-0.5 rounded">
                  PNR: {booking.booking_code}
                </span>
              </div>

              <div class="p-4 space-y-3 text-xs font-mono">
                {#each booking.tickets || [] as t}
                  <div class="flex items-center justify-between gap-3 bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-3">
                    <div>
                      <div class="font-bold text-slate-900 dark:text-white">{t.passenger_name}</div>
                      <div class="text-[11px] text-slate-500">
                        Ticket #{t.ticket_id} &middot; Seat {t.seat_number || 'Confirmed'} &middot; ${Number(t.price || 0).toFixed(2)}
                      </div>
                    </div>
                    <a
                      href={bookingsApi.getTicketPdfUrl(t.ticket_id)}
                      target="_blank"
                      rel="noreferrer"
                      class="shrink-0 bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-[11px] px-3 py-1.5 rounded"
                    >
                      PDF Pass
                    </a>
                  </div>
                {/each}

                <div class="flex items-center justify-between pt-2 border-t border-slate-200 dark:border-slate-800">
                  <span class="text-slate-500 uppercase">Total Paid</span>
                  <span class="font-bold text-emerald-600 dark:text-emerald-400 text-sm">
                    ${Number(booking.total_amount || 0).toFixed(2)}
                  </span>
                </div>

                <div class="flex gap-2 pt-1">
                  <button
                    type="button"
                    onclick={() => navigateFromDrawer('/my-bookings')}
                    class="flex-1 bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-[11px] py-2 px-3 rounded-lg cursor-pointer"
                  >
                    My Trips
                  </button>
                  <button
                    type="button"
                    onclick={() => navigateFromDrawer('/routes')}
                    class="bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-[11px] py-2 px-3 rounded-lg cursor-pointer"
                  >
                    Flights
                  </button>
                </div>
              </div>
            </div>
          {/if}

          {#if assistantState.errorMessage}
            <div class="bg-red-50 dark:bg-red-950/60 border border-red-300 dark:border-red-800 text-red-700 dark:text-red-300 rounded-lg px-4 py-3 text-xs font-medium">
              {assistantState.errorMessage}
            </div>
          {/if}
        </div>

        <!-- Prompt Input Bar -->
        <form onsubmit={handleSubmit} class="p-4 border-t border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shrink-0 space-y-2">
          <div class="flex gap-2">
            <input
              type="text"
              bind:value={inputMessage}
              maxlength={2000}
              disabled={assistantState.isSending}
              placeholder="e.g. Book 1 Economy window seat JFK to LAX tomorrow..."
              class="flex-1 px-3.5 py-2.5 text-sm rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white placeholder:text-slate-400 focus:outline-none focus:border-sky-600"
            />
            <button
              type="submit"
              disabled={assistantState.isSending || !inputMessage.trim()}
              class="px-4 py-2.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white font-bold uppercase text-xs tracking-wider transition-colors cursor-pointer"
            >
              Send
            </button>
          </div>
          <div class="text-[11px] text-slate-400 font-mono">
            Seats are held before purchase. Tickets issue only after confirmation.
          </div>
        </form>
      {/if}
    </aside>
  </div>
{/if}
