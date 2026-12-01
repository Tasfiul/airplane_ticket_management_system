<script lang="ts">
  import Navbar from './lib/components/common/Navbar.svelte';
  import Toast from './lib/components/common/Toast.svelte';
  import AssistantDrawer from './lib/components/assistant/AssistantDrawer.svelte';
  import ChaosPanel from './lib/components/chaos/ChaosPanel.svelte';
  import { router } from './lib/router/router.svelte';
  import { auth } from './lib/state/auth.svelte';

  // Normal User / Passenger Routes
  import Home from './routes/Home.svelte';
  import RoutesView from './routes/RoutesView.svelte';
  import SeatSelection from './routes/SeatSelection.svelte';
  import Checkout from './routes/Checkout.svelte';
  import BookingConfirmation from './routes/BookingConfirmation.svelte';
  import PnrLookup from './routes/PnrLookup.svelte';
  import MyBookings from './routes/MyBookings.svelte';
  import AuthView from './routes/AuthView.svelte';
  import NotFound from './routes/NotFound.svelte';

  // Admin-Level Routes
  import AdminDashboard from './routes/AdminDashboard.svelte';

  // Derive dynamic route matching with Svelte 5 Runes
  let seatRouteMatch = $derived(router.match('/flights/:id/seats'));
  let isAdminRoute = $derived(
    router.currentPath === '/admin' ||
      router.currentPath.startsWith('/admin/') ||
      router.currentPath === '/metrics' ||
      router.currentPath.startsWith('/metrics/') ||
      router.currentPath === '/pnr' ||
      router.currentPath.startsWith('/pnr/')
  );
</script>

<div class="min-h-screen flex flex-col bg-slate-100 dark:bg-slate-950 text-slate-900 dark:text-slate-100 font-sans selection:bg-slate-900 selection:text-white dark:selection:bg-white dark:selection:text-slate-900">
  <!-- Top Navigation (Solid Anti-AI Design, Real HTML5 History URL Links) -->
  <Navbar />

  <!-- Main View Container Matched to HTML5 History Path -->
  <main class="flex-1 pb-16">
    {#if isAdminRoute}
      {#if router.currentPath === '/admin/login'}
        <AuthView initialMode="login" adminMode={true} />
      {:else if !auth.isAuthenticated}
        <AuthView initialMode="login" adminMode={true} />
      {:else if !auth.isAdmin}
        <div class="max-w-xl mx-auto px-4 py-16 text-center space-y-5">
          <div class="bg-white dark:bg-slate-900 border border-red-300 dark:border-red-800 rounded-2xl p-10 shadow-sm space-y-4">
            <div class="inline-block px-3 py-1 bg-red-100 dark:bg-red-900/50 text-red-700 dark:text-red-300 font-mono text-xs font-bold uppercase rounded">
              403 &middot; Administrator Access Required
            </div>
            <h1 class="text-2xl font-extrabold font-sans text-slate-900 dark:text-white">
              Restricted Operations Area
            </h1>
            <p class="text-xs sm:text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
              Your passenger account (<span class="font-mono font-semibold">{auth.customer?.email}</span>) does not have administrator privileges to access operations telemetry, fleet inventory, flight scheduling consoles, or booking management.
            </p>
            <div class="pt-3 flex flex-col sm:flex-row items-center justify-center gap-3">
              <a
                href="/"
                class="w-full sm:w-auto bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase text-xs px-5 py-2.5 rounded-xl transition-colors inline-block"
              >
                Return to Passenger Home
              </a>
              <a
                href="/my-bookings"
                class="w-full sm:w-auto bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 font-bold uppercase text-xs px-5 py-2.5 rounded-xl transition-colors inline-block"
              >
                My Trips
              </a>
            </div>
          </div>
        </div>
      {:else if router.currentPath === '/pnr' || router.currentPath.startsWith('/pnr/')}
        <PnrLookup />
      {:else}
        <AdminDashboard
          initialTab={router.currentPath.startsWith('/admin/fleet')
            ? 'fleet'
            : router.currentPath.startsWith('/admin/flights')
              ? 'flights'
              : 'telemetry'}
        />
      {/if}
    {:else if router.currentPath === '/'}
      <Home />
    {:else if router.currentPath.startsWith('/routes')}
      <RoutesView />
    {:else if seatRouteMatch.matched}
      {#key `${seatRouteMatch.params.id}:${router.currentSearch}`}
        <SeatSelection flightId={parseInt(seatRouteMatch.params.id, 10)} />
      {/key}
    {:else if router.currentPath === '/checkout'}
      <Checkout />
    {:else if router.currentPath.startsWith('/booking-confirmation')}
      <BookingConfirmation />
    {:else if router.currentPath.startsWith('/my-bookings')}
      <MyBookings />
    {:else if router.currentPath === '/login'}
      <AuthView initialMode="login" />
    {:else if router.currentPath === '/register'}
      <AuthView initialMode="register" />
    {:else}
      <NotFound />
    {/if}
  </main>

  <!-- Global Toast / Rate-Limit Cooldown Monitor -->
  <Toast />

  <!-- AI Ticket Booking Assistant Drawer -->
  {#if !isAdminRoute}
    <AssistantDrawer />
  {/if}

  <!-- Gremlins.js In-Browser Chaos Engine HUD (Active only when QA testing with ?chaos=) -->
  {#if router.getQueryParams().chaos}
    <ChaosPanel />
  {/if}

  <!-- Professional Airline Footer -->
  <footer class="bg-white dark:bg-slate-900 border-t border-slate-200 dark:border-slate-800 py-8 text-xs text-slate-500">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4 font-sans">
      <div class="text-center sm:text-left flex items-center gap-3">
        <div class="font-bold uppercase tracking-wider text-slate-900 dark:text-white font-mono flex items-center gap-2">
          <span>SkyPal Commercial Airlines Inc.</span>
        </div>
        <span class="text-slate-300 dark:text-slate-700 hidden sm:inline">|</span>
        <p class="text-[11px] text-slate-400">
          &copy; 2026 SkyPal Airlines. Passenger air transportation across North American commercial hub corridors.
        </p>
      </div>

      <div class="flex items-center gap-5 text-[11px] font-mono">
        {#if auth.isAdmin}
          <a href="/admin" class="hover:text-slate-900 dark:hover:text-white transition-colors">Admin Console</a>
          <a href="/admin/metrics" class="hover:text-slate-900 dark:hover:text-white transition-colors">Telemetry</a>
          <a href="/admin/fleet" class="hover:text-slate-900 dark:hover:text-white transition-colors">Fleet</a>
          <a href="/pnr" class="hover:text-slate-900 dark:hover:text-white transition-colors">Manage Booking</a>
        {:else}
          <a href="/routes" class="hover:text-slate-900 dark:hover:text-white transition-colors">Flight Schedule</a>
          <a href="/my-bookings" class="hover:text-slate-900 dark:hover:text-white transition-colors">My Trips</a>
        {/if}
      </div>
    </div>
  </footer>
</div>
