<script lang="ts">
  import { router } from '../lib/router/router.svelte';
</script>

<div class="max-w-2xl mx-auto px-4 py-16 text-center space-y-6">
  <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-md p-10 shadow-sm space-y-4">
    <div class="inline-block px-3 py-1 bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-xs font-bold uppercase rounded">
      404 &middot; Page Not Found
    </div>

    <h1 class="text-3xl font-extrabold uppercase font-mono tracking-wide text-slate-900 dark:text-white">
      Page Not Found
    </h1>

    <p class="text-xs text-slate-500 max-w-md mx-auto leading-relaxed">
      The flight page or itinerary link you requested could not be located. Return to the homepage or check our scheduled flight routes.
    </p>

    <div class="pt-4 flex flex-col sm:flex-row items-center justify-center gap-3">
      <a
        href="/"
        class="w-full sm:w-auto bg-slate-900 dark:bg-white text-white dark:text-slate-950 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors inline-block"
      >
        Return to Home
      </a>
      <a
        href="/routes"
        class="w-full sm:w-auto bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs px-5 py-2.5 rounded transition-colors inline-block"
      >
        Explore Routes
      </a>
    </div>
  </div>
</div>
