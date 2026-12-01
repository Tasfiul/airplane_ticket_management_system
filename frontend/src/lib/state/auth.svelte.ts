import type { Customer } from '../types/customer';
import { setUnauthorizedListener } from '../api/client';
import { activeBooking } from './booking.svelte';
import { assistantState } from './assistant.svelte';

class AuthState {
  customer = $state<Customer | null>(null);
  token = $state<string | null>(null);
  isAuthenticated = $derived(!!this.token && !!this.customer);
  isAdmin = $derived(this.isAuthenticated && this.customer?.role === 'ADMIN');

  constructor() {
    if (typeof window !== 'undefined') {
      const savedToken = localStorage.getItem('skyline_token');
      const savedCust = localStorage.getItem('skyline_customer');
      if (savedToken && savedCust) {
        try {
          this.token = savedToken;
          this.customer = JSON.parse(savedCust);
        } catch {
          this.logout();
        }
      }
      setUnauthorizedListener(() => {
        this.logout();
      });
    }
  }

  setSession(token: string, customer: Customer) {
    this.token = token;
    this.customer = customer;
    if (typeof window !== 'undefined') {
      localStorage.setItem('skyline_token', token);
      localStorage.setItem('skyline_customer', JSON.stringify(customer));
    }
  }

  logout() {
    this.token = null;
    this.customer = null;
    if (typeof window !== 'undefined') {
      localStorage.removeItem('skyline_token');
      localStorage.removeItem('skyline_customer');
    }
    // Clean up any held seat in Redis and sessionStorage when signing out
    activeBooking.releaseActiveHold();
    assistantState.clearLocalState();
  }
}

export const auth = new AuthState();
