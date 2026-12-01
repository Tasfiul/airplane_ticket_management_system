<script lang="ts">
  import { setRateLimitListener } from '../../api/client';

  let rateLimitSeconds = $state<number | null>(null);
  let customMessage = $state<string | null>(null);
  let messageType = $state<'error' | 'success' | 'info'>('info');

  let countdownInterval: any = null;

  setRateLimitListener((seconds: number) => {
    rateLimitSeconds = seconds;
    if (countdownInterval) clearInterval(countdownInterval);

    countdownInterval = setInterval(() => {
      if (rateLimitSeconds === null || rateLimitSeconds <= 1) {
        rateLimitSeconds = null;
        clearInterval(countdownInterval);
      } else {
        rateLimitSeconds -= 1;
      }
    }, 1000);
  });
</script>

{#if rateLimitSeconds !== null}
  <div class="fixed bottom-6 right-6 z-50 max-w-md w-full bg-amber-500 text-slate-950 px-5 py-4 rounded-md shadow-2xl border-2 border-slate-950 font-sans">
    <div class="flex items-center justify-between">
      <div class="font-bold uppercase tracking-wider text-xs">Rate Limit Protection Active</div>
      <span class="font-mono font-bold text-sm bg-slate-950 text-amber-400 px-2 py-0.5 rounded">
        {rateLimitSeconds}s
      </span>
    </div>
    <div class="text-xs mt-1 font-medium leading-relaxed">
      Sliding window rate limit reached. Re-enabling requests automatically in {rateLimitSeconds} seconds.
    </div>
  </div>
{/if}

{#if customMessage}
  <div class="fixed bottom-6 left-6 z-50 max-w-sm w-full bg-slate-900 text-white px-5 py-3 rounded-md shadow-xl border border-slate-800 text-sm flex justify-between items-center">
    <span>{customMessage}</span>
    <button
      type="button"
      onclick={() => (customMessage = null)}
      class="text-slate-400 hover:text-white text-xs font-bold uppercase ml-4"
    >
      Dismiss
    </button>
  </div>
{/if}
