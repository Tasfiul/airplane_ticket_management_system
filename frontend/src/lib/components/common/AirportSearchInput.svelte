<script lang="ts">
  import type { Airport } from '../../types/flight';

  let {
    id,
    label,
    value = $bindable(''),
    airports = [],
    placeholder = 'City or airport (e.g. JFK, New York)',
    onchange
  }: {
    id: string;
    label: string;
    value: string;
    airports: Airport[];
    placeholder?: string;
    onchange?: () => void;
  } = $props();

  let searchQuery = $state('');
  let isOpen = $state(false);
  let highlightedIndex = $state(0);
  let isTyping = $state(false);

  // Sync display text when value changes externally (e.g. initial load or airport swap)
  $effect(() => {
    if (!isTyping) {
      if (value && airports.length > 0) {
        const match = airports.find(a => a.code.toUpperCase() === value.toUpperCase());
        if (match) {
          searchQuery = `${match.code} — ${match.city} (${match.name})`;
        } else {
          searchQuery = value;
        }
      } else if (!value) {
        searchQuery = '';
      }
    }
  });

  // Filter airports strictly based on user query
  let matchingAirports = $derived.by(() => {
    if (!searchQuery.trim()) return airports;
    const q = searchQuery.toLowerCase().trim();

    // If query matches the full formatted label of the already-selected airport, show all on focus
    const current = airports.find(a => a.code.toUpperCase() === value.toUpperCase());
    if (current && searchQuery === `${current.code} — ${current.city} (${current.name})`) {
      return airports;
    }

    // Filter strictly by code, city, or airport name
    return airports.filter(a =>
      a.code.toLowerCase().includes(q) ||
      a.city.toLowerCase().includes(q) ||
      a.name.toLowerCase().includes(q)
    );
  });

  function selectAirport(a: Airport) {
    isTyping = false;
    value = a.code;
    searchQuery = `${a.code} — ${a.city} (${a.name})`;
    isOpen = false;
    onchange?.();
  }

  function handleInput(e: Event) {
    const val = (e.target as HTMLInputElement).value;
    isTyping = true;
    searchQuery = val;
    isOpen = true;
    highlightedIndex = 0;

    // If completely cleared, clear value
    if (val.trim() === '') {
      value = '';
      onchange?.();
    }
  }

  function handleKeyDown(e: KeyboardEvent) {
    if (!isOpen && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      isOpen = true;
      return;
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      highlightedIndex = (highlightedIndex + 1) % Math.max(1, matchingAirports.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      highlightedIndex = (highlightedIndex - 1 + matchingAirports.length) % Math.max(1, matchingAirports.length);
    } else if (e.key === 'Enter') {
      if (isOpen && matchingAirports.length > 0 && matchingAirports[highlightedIndex]) {
        e.preventDefault();
        selectAirport(matchingAirports[highlightedIndex]);
      }
    } else if (e.key === 'Escape') {
      isOpen = false;
    }
  }

  function handleFocus() {
    isOpen = true;
    highlightedIndex = 0;
  }

  function handleBlur() {
    setTimeout(() => {
      isOpen = false;
      isTyping = false;

      // Check if typed text matches an exact 3-letter IATA airport code
      const exactCodeMatch = airports.find(a => a.code.toUpperCase() === searchQuery.trim().toUpperCase());
      if (exactCodeMatch) {
        selectAirport(exactCodeMatch);
        return;
      }

      // Check if typed text matches an airport name or city exactly
      const exactCityMatch = airports.find(a =>
        a.city.toLowerCase() === searchQuery.trim().toLowerCase() ||
        a.name.toLowerCase() === searchQuery.trim().toLowerCase()
      );
      if (exactCityMatch) {
        selectAirport(exactCityMatch);
        return;
      }

      // If user had a selected value and blurred without choosing a new one, restore the formatted name
      if (value) {
        const match = airports.find(a => a.code.toUpperCase() === value.toUpperCase());
        if (match) {
          searchQuery = `${match.code} — ${match.city} (${match.name})`;
        }
      } else if (!searchQuery.trim()) {
        value = '';
        searchQuery = '';
      }
    }, 200);
  }

  function clearInput() {
    isTyping = false;
    value = '';
    searchQuery = '';
    isOpen = false;
    onchange?.();
  }
</script>

<div class="relative w-full">
  <label for={id} class="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-1.5 font-sans">
    {label}
  </label>
  <div class="relative">
    <input
      {id}
      type="text"
      autocomplete="off"
      value={searchQuery}
      oninput={handleInput}
      onkeydown={handleKeyDown}
      onfocus={handleFocus}
      onblur={handleBlur}
      {placeholder}
      class="w-full bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white placeholder:text-slate-400 dark:placeholder:text-slate-500 rounded-xl pl-4 pr-10 py-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-sky-500 font-sans shadow-sm transition-colors"
    />

    {#if searchQuery}
      <button
        type="button"
        onclick={clearInput}
        class="absolute right-3.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors p-1 rounded-full text-xs flex items-center justify-center"
        title="Clear search"
      >
        ✕
      </button>
    {/if}
  </div>

  {#if isOpen}
    <div class="absolute left-0 right-0 top-full mt-1.5 max-h-60 overflow-y-auto bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl z-50 py-1 divide-y divide-slate-100 dark:divide-slate-800">
      {#if matchingAirports.length === 0}
        <div class="px-4 py-3 text-xs text-slate-400 dark:text-slate-500 text-center font-sans">
          No matching airports found
        </div>
      {:else}
        {#each matchingAirports as a, index}
          <button
            type="button"
            onmousedown={() => selectAirport(a)}
            class="w-full text-left px-4 py-2.5 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors flex items-center justify-between text-xs {index === highlightedIndex ? 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white font-semibold' : 'text-slate-800 dark:text-slate-200'}"
          >
            <div>
              <span class="font-bold font-mono text-sm mr-2 text-slate-900 dark:text-white">{a.code}</span>
              <span class="font-semibold">{a.city}</span>
              <span class="text-slate-400 dark:text-slate-400 text-[11px] block font-sans">{a.name}</span>
            </div>
            <span class="text-xs text-slate-400 font-mono">USA</span>
          </button>
        {/each}
      {/if}
    </div>
  {/if}
</div>
