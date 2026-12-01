<script lang="ts">
  let { size = 'md' }: { size?: 'sm' | 'md' | 'lg' } = $props();

  const dimensions = $derived(
    size === 'sm' ? 'w-6 h-6' : size === 'lg' ? 'w-10 h-10' : 'w-8 h-8'
  );
</script>

<div class="relative flex items-center justify-center {dimensions} rounded-lg bg-sky-600 shadow-sm text-white flex-shrink-0">
  <svg class="w-5/6 h-5/6 drop-shadow-sm" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
    <!-- Aerodynamic Jet Wing Silhouette -->
    <path
      d="M6 23L26 9L22 19L15 21L11 25L9.5 23.5L11.5 20.5L6 23Z"
      fill="currentColor"
    />
    <!-- Jet Stream Arc -->
    <path
      d="M5 26C11 24 17 21 21 16"
      stroke="#BAE6FD"
      stroke-width="1.5"
      stroke-linecap="round"
      opacity="0.8"
    />
    <!-- Beacon Point -->
    <circle cx="26" cy="9" r="1.5" fill="#FDE047" />
  </svg>
</div>
