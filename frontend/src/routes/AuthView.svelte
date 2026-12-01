<script lang="ts">
  import { onMount } from 'svelte';
  import { authApi } from '../lib/api/auth';
  import { auth } from '../lib/state/auth.svelte';
  import { activeBooking } from '../lib/state/booking.svelte';
  import { router } from '../lib/router/router.svelte';

  let { initialMode = 'login', adminMode = false, onSuccess }: {
    initialMode?: 'login' | 'register';
    adminMode?: boolean;
    onSuccess?: () => void;
  } = $props();

  let mode = $state<'login' | 'register'>('login');
  let email = $state('');
  let password = $state('');
  let firstName = $state('');
  let lastName = $state('');
  let city = $state('Dallas');
  let dateOfBirth = $state('1995-05-15');

  let isLoading = $state(false);
  let authError = $state<string | null>(null);

  onMount(() => {
    if (initialMode) {
      mode = initialMode;
    }
  });

  function switchMode(newMode: 'login' | 'register') {
    mode = newMode;
    const query = router.getQueryParams();
    const redirectSuffix = query.redirect ? `?redirect=${encodeURIComponent(query.redirect)}` : '';
    router.navigate((newMode === 'login' ? '/login' : '/register') + redirectSuffix, true);
  }

  async function handleSubmit() {
    isLoading = true;
    authError = null;

    try {
      if (mode === 'login') {
        const res = await authApi.login({ email: email.trim(), password });
        if (adminMode && res.customer?.role !== 'ADMIN') {
          auth.logout();
          authError = 'Administrator privileges required. This account is a standard passenger account.';
          return;
        }
        auth.setSession(res.access_token, res.customer);
      } else {
        await authApi.register({
          first_name: firstName.trim(),
          last_name: lastName.trim(),
          email: email.trim(),
          password,
          city: city.trim() || 'New York',
          country: 'USA',
          date_of_birth: dateOfBirth,
        });
        // Auto-login after registration
        const loginRes = await authApi.login({ email: email.trim(), password });
        auth.setSession(loginRes.access_token, loginRes.customer);
      }

      const query = router.getQueryParams();
      if (query.redirect) {
        router.navigate(decodeURIComponent(query.redirect));
      } else if (onSuccess) {
        onSuccess();
      } else if (auth.isAdmin) {
        router.navigate('/admin');
      } else if (activeBooking.isHolding) {
        router.navigate('/checkout');
      } else {
        router.navigate('/my-bookings');
      }
    } catch (err: any) {
      authError = err.message || 'Authentication failed. Please verify credentials.';
    } finally {
      isLoading = false;
    }
  }
</script>

<div class="max-w-md mx-auto px-4 py-12">
  <div class="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 sm:p-8 shadow-sm">
    <div class="border-b border-slate-200 dark:border-slate-800 pb-4 mb-6 text-center">
      {#if adminMode}
        <span class="inline-block px-2.5 py-0.5 mb-2 rounded bg-amber-500 text-slate-950 font-mono text-[10px] font-extrabold uppercase tracking-wider">
          Restricted Operations Portal
        </span>
      {/if}
      <h1 class="font-sans text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white">
        {adminMode ? 'Administrator Sign In' : mode === 'login' ? 'Passenger Sign In' : 'Create Passenger Account'}
      </h1>
      <p class="text-xs text-slate-500 dark:text-slate-400 mt-1.5">
        {adminMode
          ? 'Sign in with your administrator credentials to access telemetry, fleet, and flight operations'
          : 'Manage flight itineraries, access PDF boarding passes, and hold seats'}
      </p>
    </div>

    <!-- Tab Selector (hidden in admin-only login mode) -->
    {#if !adminMode}
      <div class="grid grid-cols-2 gap-2 p-1 bg-slate-100 dark:bg-slate-800 rounded-xl mb-6">
        <button
          type="button"
          onclick={() => switchMode('login')}
          class="py-2 text-xs font-bold uppercase rounded-lg transition-all {mode === 'login' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}"
        >
          Sign In
        </button>
        <button
          type="button"
          onclick={() => switchMode('register')}
          class="py-2 text-xs font-bold uppercase rounded-lg transition-all {mode === 'register' ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'}"
        >
          Register
        </button>
      </div>
    {/if}

    {#if authError}
      <div class="mb-5 p-3.5 bg-red-100 dark:bg-red-900 border border-red-300 dark:border-red-700 text-red-900 dark:text-red-100 text-xs font-semibold rounded-xl">
        {authError}
      </div>
    {/if}

    <form onsubmit={(e) => { e.preventDefault(); handleSubmit(); }} class="space-y-4">
      {#if mode === 'register'}
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="auth-fn" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
              First Name
            </label>
            <input
              id="auth-fn"
              type="text"
              bind:value={firstName}
              placeholder="e.g. Alice"
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500"
              required
            />
          </div>
          <div>
            <label for="auth-ln" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
              Last Name
            </label>
            <input
              id="auth-ln"
              type="text"
              bind:value={lastName}
              placeholder="e.g. Smith"
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500"
              required
            />
          </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="auth-city" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
              City
            </label>
            <input
              id="auth-city"
              type="text"
              bind:value={city}
              placeholder="e.g. Dallas"
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500"
              required
            />
          </div>
          <div>
            <label for="auth-dob" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
              Date of Birth
            </label>
            <input
              id="auth-dob"
              type="date"
              bind:value={dateOfBirth}
              class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-sky-500"
              required
            />
          </div>
        </div>
      {/if}

      <div>
        <label for="auth-email" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
          Email Address
        </label>
        <input
          id="auth-email"
          type="email"
          bind:value={email}
          placeholder="name@example.com"
          class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-sky-500"
          required
        />
      </div>

      <div>
        <label for="auth-pwd" class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1">
          Password
        </label>
        <input
          id="auth-pwd"
          type="password"
          bind:value={password}
          placeholder="••••••••"
          class="w-full bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white rounded-xl px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500"
          required
        />
      </div>

      <button
        type="submit"
        disabled={isLoading}
        class="w-full bg-sky-600 hover:bg-sky-500 text-white font-bold uppercase tracking-wider text-xs py-3.5 rounded-xl shadow-md transition-all disabled:opacity-50 mt-2"
      >
        {isLoading ? 'Verifying Credentials...' : mode === 'login' ? 'Sign In' : 'Create Account'}
      </button>
    </form>
  </div>
</div>
