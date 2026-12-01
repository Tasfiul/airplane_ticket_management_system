<script lang="ts">
  import { auth } from '../../state/auth.svelte';
  import { activeBooking } from '../../state/booking.svelte';
  import { assistantState } from '../../state/assistant.svelte';
  import { router } from '../../router/router.svelte';
  import Logo from './Logo.svelte';
  import ThemeToggle from './ThemeToggle.svelte';

  function formatTime(seconds: number): string {
    const m = Math.floor(seconds / 60);
    const s = seconds % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }
</script>

<header class="bg-white dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800 sticky top-0 z-40 transition-colors">
  <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
    <!-- Brand Title & Logo Mark -->
    <div class="flex items-center gap-8 h-full">
      <a
        href="/"
        class="flex items-center gap-2.5 group text-left focus:outline-none"
      >
        <Logo size="sm" />
        <span class="font-extrabold text-xl tracking-tight text-slate-900 dark:text-white font-sans">
          Sky<span class="text-sky-500 dark:text-sky-400">Pal</span>
        </span>
      </a>

      <!-- Clean Navigation Links Separated by Role (Admin vs Passenger) -->
      <nav class="hidden md:flex items-center gap-1 h-full">
        {#if auth.isAdmin}
          <a
            href="/admin"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath === '/admin' ? 'text-amber-600 dark:text-amber-400 border-amber-500 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Admin Console
          </a>

          <a
            href="/admin/metrics"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath.startsWith('/admin/metrics') || router.currentPath.startsWith('/metrics') ? 'text-amber-600 dark:text-amber-400 border-amber-500 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Operations Telemetry
          </a>

          <a
            href="/admin/fleet"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath.startsWith('/admin/fleet') ? 'text-amber-600 dark:text-amber-400 border-amber-500 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Fleet Catalog
          </a>

          <a
            href="/admin/flights"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath.startsWith('/admin/flights') ? 'text-amber-600 dark:text-amber-400 border-amber-500 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Flight Ops
          </a>

          <a
            href="/pnr"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath === '/pnr' || router.currentPath.startsWith('/pnr/') ? 'text-amber-600 dark:text-amber-400 border-amber-500 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Manage Booking
          </a>
        {:else}
          <a
            href="/routes"
            class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath.startsWith('/routes') ? 'text-sky-600 dark:text-sky-400 border-sky-600 dark:border-sky-400 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
          >
            Flights & Schedules
          </a>

          {#if auth.isAuthenticated}
            <a
              href="/my-bookings"
              class="h-full inline-flex items-center px-4 text-sm font-semibold border-b-2 transition-all duration-150 {router.currentPath.startsWith('/my-bookings') ? 'text-sky-600 dark:text-sky-400 border-sky-600 dark:border-sky-400 font-bold' : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white border-transparent hover:border-slate-300 dark:hover:border-slate-700'}"
            >
              My Trips
            </a>
          {/if}
        {/if}
      </nav>
    </div>

    <!-- Right Controls: Assistant, Hold Ticker, Auth, Theme -->
    <div class="flex items-center gap-3.5">
      {#if !auth.isAdmin}
        <button
          type="button"
          data-chaos-ignore="true"
          onclick={() => assistantState.toggle()}
          class="text-xs font-bold uppercase px-3 py-1.5 rounded-md border transition-colors cursor-pointer {assistantState.isOpen ? 'bg-slate-900 dark:bg-white text-white dark:text-slate-950 border-slate-900 dark:border-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 border-slate-300 dark:border-slate-700 hover:bg-slate-200 dark:hover:bg-slate-700'}"
        >
          Booking Assistant
        </button>
      {/if}

      <!-- Active Seat Hold Timer Badge -->
      {#if activeBooking.isHolding}
        <a
          href="/checkout"
          class="bg-amber-500 text-slate-950 px-3 py-1.5 rounded-md text-xs font-bold uppercase tracking-wider flex items-center gap-2 hover:bg-amber-400 transition-colors shadow-sm"
        >
          <span>Hold Active</span>
          <span class="font-mono bg-slate-950 text-amber-400 px-1.5 py-0.5 rounded text-xs">
            {formatTime(activeBooking.secondsRemaining)}
          </span>
        </a>
      {/if}

      <!-- Theme Toggle Button -->
      <ThemeToggle />

      <!-- Auth State Button (Links to /login, /my-bookings, or /admin) -->
      {#if auth.isAuthenticated}
        <div class="flex items-center gap-2.5">
          {#if auth.isAdmin}
            <span class="px-2 py-0.5 rounded bg-amber-500 text-slate-950 font-mono text-[10px] font-extrabold uppercase tracking-wider">
              Admin
            </span>
          {/if}
          <a
            href={auth.isAdmin ? '/admin' : '/my-bookings'}
            class="text-xs font-mono text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hidden sm:inline"
          >
            {auth.customer?.email}
          </a>
          <button
            type="button"
            onclick={() => {
              const wasAdmin = auth.isAdmin;
              auth.logout();
              if (
                wasAdmin ||
                router.currentPath.startsWith('/admin') ||
                router.currentPath.startsWith('/metrics') ||
                router.currentPath === '/pnr' ||
                router.currentPath.startsWith('/pnr/')
              ) {
                router.navigate('/login');
              }
            }}
            class="text-xs font-bold uppercase px-3 py-1.5 rounded-md bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 hover:bg-slate-300 dark:hover:bg-slate-700 transition-colors cursor-pointer"
          >
            Sign Out
          </button>
        </div>
      {:else}
        <a
          href="/login"
          class="text-xs font-bold uppercase px-4 py-2 rounded-md bg-sky-600 hover:bg-sky-500 text-white shadow-sm transition-all"
        >
          Sign In
        </a>
      {/if}
    </div>
  </div>
</header>
