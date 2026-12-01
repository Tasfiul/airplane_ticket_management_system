<script lang="ts">
  import { theme } from '../../state/theme.svelte';
  import Sun from '@lucide/svelte/icons/sun';
  import Moon from '@lucide/svelte/icons/moon';
</script>

<button
  type="button"
  onclick={() => theme.toggle()}
  class="p-2 rounded-md bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-300 dark:hover:bg-slate-700 transition-colors focus:outline-none focus:ring-2 focus:ring-slate-400"
  aria-label="Toggle Color Theme"
  title="Toggle Theme"
>
  {#if theme.isDark}
    <Sun class="w-4 h-4 text-amber-400" />
  {:else}
    <Moon class="w-4 h-4 text-slate-700" />
  {/if}
</button>
