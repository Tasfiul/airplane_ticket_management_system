<script lang="ts">
  import { onMount } from 'svelte';
  import { chaosRunner, CHAOS_PRESETS, type ChaosConfig } from '../../chaos/gremlins';
  import { router } from '../../router/router.svelte';

  let isOpen = $state(false);
  let preset = $state<'gentle' | 'medium' | 'spicy'>('gentle');
  let clicker = $state(true);
  let formFiller = $state(true);
  let scroller = $state(true);
  let typer = $state(true);
  let toucher = $state(false);

  // Reactive state mirrored from chaos runner
  let isRunning = $state(chaosRunner.isRunning);
  let currentAction = $state(chaosRunner.currentAction);
  let totalActions = $state(chaosRunner.totalActions);
  let fps = $state(chaosRunner.fps);
  let errorsCount = $state(chaosRunner.errorsCount);
  let lastAction = $state(chaosRunner.lastActionDescription);

  onMount(() => {
    // Subscribe to runner telemetry
    const unsubscribe = chaosRunner.subscribe(() => {
      isRunning = chaosRunner.isRunning;
      currentAction = chaosRunner.currentAction;
      totalActions = chaosRunner.totalActions;
      fps = chaosRunner.fps;
      errorsCount = chaosRunner.errorsCount;
      lastAction = chaosRunner.lastActionDescription;
    });

    // Keyboard shortcut: Ctrl + Shift + G to toggle HUD
    const handleKeydown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === 'G' || e.key === 'g')) {
        e.preventDefault();
        isOpen = !isOpen;
      }
    };
    window.addEventListener('keydown', handleKeydown);

    // Auto-run if query param ?chaos=... is present
    const q = router.getQueryParams();
    if (q.chaos) {
      isOpen = true;
      if (q.chaos === 'spicy' || q.chaos === 'medium' || q.chaos === 'gentle') {
        preset = q.chaos;
      }
      setTimeout(() => {
        handleUnleash();
      }, 800);
    }

    return () => {
      unsubscribe();
      window.removeEventListener('keydown', handleKeydown);
    };
  });

  async function handleUnleash() {
    const config: ChaosConfig = {
      preset,
      nbActions: CHAOS_PRESETS[preset].nbActions,
      delayMs: CHAOS_PRESETS[preset].delayMs,
      species: {
        clicker,
        formFiller,
        scroller,
        typer,
        toucher,
      },
      maxErrors: 8,
    };
    await chaosRunner.run(config);
  }

  function handleStop() {
    chaosRunner.stop();
  }
</script>

<!-- Wrap in container with data-chaos-ignore so Gremlins never click the stop button or controls -->
<div data-chaos-ignore class="fixed bottom-4 right-4 z-50 font-mono select-none">
  {#if !isOpen}
    <!-- Minimized Launch Badge -->
    <button
      type="button"
      onclick={() => (isOpen = true)}
      class="bg-slate-900 text-white dark:bg-white dark:text-slate-950 border border-slate-700 dark:border-slate-300 px-3 py-1.5 rounded shadow-lg text-[11px] font-bold uppercase tracking-wider flex items-center gap-2 hover:bg-slate-800 dark:hover:bg-slate-100 transition-transform active:scale-95 opacity-80 hover:opacity-100"
      title="Open Gremlins.js Chaos Testing Console (Ctrl+Shift+G)"
    >
      <span class="w-2 h-2 rounded-full {isRunning ? 'bg-red-500 animate-ping' : 'bg-emerald-500'}"></span>
      <span>QA Monkey Test</span>
      <span class="text-[9px] bg-slate-800 text-slate-300 dark:bg-slate-200 dark:text-slate-800 px-1 py-0.5 rounded font-mono">
        {isRunning ? 'TESTING' : 'READY'}
      </span>
    </button>
  {:else}
    <!-- Expanded Industrial Anti-AI Control Console -->
    <div class="w-80 sm:w-96 bg-slate-950 text-slate-100 border-2 border-slate-700 rounded-md p-5 shadow-2xl space-y-4">
      <!-- Header Bar -->
      <div class="flex items-center justify-between border-b border-slate-800 pb-3">
        <div class="flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full {isRunning ? 'bg-red-500 animate-pulse' : 'bg-amber-400'}"></span>
          <span class="font-bold text-xs uppercase tracking-wider text-white">QA Monkey Testing &middot; Gremlins.js</span>
        </div>
        <button
          type="button"
          onclick={() => (isOpen = false)}
          class="text-xs text-slate-400 hover:text-white px-2 py-0.5 bg-slate-900 rounded border border-slate-800 hover:border-slate-600 transition-colors"
        >
          Close
        </button>
      </div>

      <!-- Live Telemetry Bar -->
      <div class="grid grid-cols-3 gap-2 text-center text-xs">
        <div class="bg-slate-900 border border-slate-800 p-2 rounded">
          <div class="text-[10px] text-slate-400 uppercase">Progress</div>
          <div class="font-bold text-white mt-0.5">
            {currentAction} / {totalActions || CHAOS_PRESETS[preset].nbActions}
          </div>
        </div>

        <div class="bg-slate-900 border border-slate-800 p-2 rounded">
          <div class="text-[10px] text-slate-400 uppercase">Engine FPS</div>
          <div class="font-bold mt-0.5 {fps >= 40 ? 'text-emerald-400' : fps >= 20 ? 'text-amber-400' : 'text-red-400'}">
            {fps} FPS
          </div>
        </div>

        <div class="bg-slate-900 border border-slate-800 p-2 rounded">
          <div class="text-[10px] text-slate-400 uppercase">Errors</div>
          <div class="font-bold mt-0.5 {errorsCount === 0 ? 'text-emerald-400' : 'text-red-400'}">
            {errorsCount}
          </div>
        </div>
      </div>

      <!-- Action Ticker -->
      <div class="bg-slate-900 border border-slate-800 p-2 rounded text-[11px] truncate text-slate-300">
        <span class="text-slate-500 uppercase text-[10px] block">Current Action:</span>
        <span class="text-amber-300 font-bold">{lastAction}</span>
      </div>

      <!-- Intensity Presets (Laptop Defense) -->
      <div class="space-y-1.5">
        <div class="text-[10px] text-slate-400 uppercase font-bold tracking-wider">
          Laptop Throttling & Intensity
        </div>
        <div class="grid grid-cols-3 gap-1.5">
          <button
            type="button"
            onclick={() => (preset = 'gentle')}
            class="py-1.5 px-2 text-xs font-bold uppercase rounded border transition-colors {preset === 'gentle' ? 'bg-emerald-600 text-white border-emerald-500' : 'bg-slate-900 text-slate-400 border-slate-800 hover:border-slate-700'}"
          >
            Gentle
          </button>
          <button
            type="button"
            onclick={() => (preset = 'medium')}
            class="py-1.5 px-2 text-xs font-bold uppercase rounded border transition-colors {preset === 'medium' ? 'bg-amber-600 text-white border-amber-500' : 'bg-slate-900 text-slate-400 border-slate-800 hover:border-slate-700'}"
          >
            Medium
          </button>
          <button
            type="button"
            onclick={() => (preset = 'spicy')}
            class="py-1.5 px-2 text-xs font-bold uppercase rounded border transition-colors {preset === 'spicy' ? 'bg-red-700 text-white border-red-600' : 'bg-slate-900 text-slate-400 border-slate-800 hover:border-slate-700'}"
          >
            Spicy
          </button>
        </div>
        <div class="text-[10px] text-slate-400 leading-tight pt-0.5">
          {CHAOS_PRESETS[preset].description}
        </div>
      </div>

      <!-- Gremlin Species Toggles -->
      <div class="space-y-1.5 pt-1">
        <div class="text-[10px] text-slate-400 uppercase font-bold tracking-wider">
          Active Gremlin Species
        </div>
        <div class="grid grid-cols-2 gap-2 text-xs">
          <label class="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
            <input type="checkbox" bind:checked={clicker} class="accent-red-500 rounded" />
            <span>Clicker</span>
          </label>
          <label class="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
            <input type="checkbox" bind:checked={formFiller} class="accent-red-500 rounded" />
            <span>Form Filler</span>
          </label>
          <label class="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
            <input type="checkbox" bind:checked={scroller} class="accent-red-500 rounded" />
            <span>Scroller</span>
          </label>
          <label class="flex items-center gap-2 cursor-pointer text-slate-300 hover:text-white">
            <input type="checkbox" bind:checked={typer} class="accent-red-500 rounded" />
            <span>Typer</span>
          </label>
        </div>
      </div>

      <!-- Control Buttons -->
      <div class="pt-2 flex gap-2">
        {#if !isRunning}
          <button
            type="button"
            onclick={handleUnleash}
            class="flex-1 bg-red-600 hover:bg-red-500 text-white font-bold uppercase text-xs tracking-wider py-2.5 rounded transition-colors active:translate-y-[1px]"
          >
            Unleash Gremlins
          </button>
        {:else}
          <button
            type="button"
            onclick={handleStop}
            class="flex-1 bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold uppercase text-xs tracking-wider py-2.5 rounded transition-colors"
          >
            Emergency Stop (Tame)
          </button>
        {/if}
      </div>

      <!-- Hotkey Hint & Target Links -->
      <div class="pt-1 border-t border-slate-900 text-[10px] text-slate-500 flex items-center justify-between">
        <span>Toggle: Ctrl + Shift + G</span>
        <span>Auto-run: ?chaos=1</span>
      </div>
    </div>
  {/if}
</div>
