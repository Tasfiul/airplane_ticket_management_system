<script lang="ts">
  interface Props {
    open: boolean;
    bookingCode?: string;
    seatsSummary?: string;
    title?: string;
    message?: string;
    isSubmitting?: boolean;
    errorMessage?: string | null;
    onConfirm: () => void | Promise<void>;
    onClose: () => void;
  }

  let {
    open,
    bookingCode = '',
    seatsSummary = '',
    title = 'Cancel Booking & Release Seats?',
    message = 'Cancelling this booking will permanently void all electronic tickets on this reservation and immediately release the seats back to public inventory. This action cannot be undone.',
    isSubmitting = false,
    errorMessage = null,
    onConfirm,
    onClose,
  }: Props = $props();

  let keepButtonEl = $state<HTMLButtonElement | null>(null);
  let wasOpen = false;

  $effect(() => {
    if (open && !wasOpen && keepButtonEl) {
      keepButtonEl.focus();
    }
    wasOpen = open;
  });

  function handleKeydown(e: KeyboardEvent) {
    if (open && e.key === 'Escape' && !isSubmitting) {
      onClose();
    }
  }

  function handleBackdropClick(e: MouseEvent) {
    if (e.target === e.currentTarget && !isSubmitting) {
      onClose();
    }
  }
</script>

<svelte:window onkeydown={handleKeydown} />

{#if open}
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <div
    role="dialog"
    aria-modal="true"
    aria-labelledby="cancel-modal-title"
    aria-describedby="cancel-modal-description"
    tabindex="-1"
    onclick={handleBackdropClick}
    class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4"
  >
    <div class="w-full max-w-md bg-white dark:bg-slate-900 border-2 border-slate-900 dark:border-slate-700 rounded-md shadow-2xl overflow-hidden">
      <!-- Warning Header -->
      <div class="bg-red-600 dark:bg-red-700 text-white px-5 py-3.5 flex items-center justify-between">
        <div class="flex items-center gap-2.5">
          <svg
            xmlns="http://www.w3.org/2000/svg"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2.2"
            stroke-linecap="round"
            stroke-linejoin="round"
            class="w-5 h-5 shrink-0 text-amber-200"
            aria-hidden="true"
          >
            <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
            <path d="M12 9v4" />
            <path d="M12 17h.01" />
          </svg>
          <span id="cancel-modal-title" class="font-mono font-bold uppercase tracking-wider text-xs">
            Cancellation Warning
          </span>
        </div>

        <button
          type="button"
          disabled={isSubmitting}
          onclick={onClose}
          aria-label="Close warning dialog"
          class="text-red-100 hover:text-white disabled:opacity-50 font-mono text-xs font-bold uppercase px-1.5 py-0.5 rounded cursor-pointer"
        >
          ✕
        </button>
      </div>

      <!-- Body -->
      <div class="p-6 space-y-4">
        <h2 class="text-base font-bold text-slate-900 dark:text-white font-sans">
          {title}
        </h2>

        {#if bookingCode || seatsSummary}
          <div class="bg-slate-100 dark:bg-slate-950 border border-slate-300 dark:border-slate-800 rounded p-3 font-mono text-xs space-y-1">
            {#if bookingCode}
              <div class="flex items-center justify-between">
                <span class="text-slate-500 uppercase">Booking Reference</span>
                <span class="font-bold text-slate-900 dark:text-white">{bookingCode}</span>
              </div>
            {/if}
            {#if seatsSummary}
              <div class="flex items-center justify-between gap-3">
                <span class="text-slate-500 uppercase shrink-0">Seats Affected</span>
                <span class="font-bold text-emerald-700 dark:text-emerald-400 text-right">{seatsSummary}</span>
              </div>
            {/if}
          </div>
        {/if}

        <p id="cancel-modal-description" class="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
          {message}
        </p>

        {#if errorMessage}
          <div class="p-3 bg-red-100 dark:bg-red-950 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded">
            {errorMessage}
          </div>
        {/if}

        <!-- Actions -->
        <div class="flex flex-col-reverse sm:flex-row sm:justify-end gap-2.5 pt-2 border-t border-slate-200 dark:border-slate-800">
          <button
            bind:this={keepButtonEl}
            type="button"
            disabled={isSubmitting}
            onclick={onClose}
            class="px-4 py-2 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs transition-colors disabled:opacity-50 cursor-pointer"
          >
            Keep Booking
          </button>

          <button
            type="button"
            disabled={isSubmitting}
            onclick={onConfirm}
            class="px-4 py-2 rounded bg-red-600 hover:bg-red-700 text-white font-bold uppercase text-xs transition-colors disabled:opacity-50 cursor-pointer"
          >
            {isSubmitting ? 'Cancelling...' : 'Yes, Cancel Booking'}
          </button>
        </div>
      </div>
    </div>
  </div>
{/if}
