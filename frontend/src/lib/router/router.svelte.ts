import { activeBooking } from '../state/booking.svelte';

class RouterState {
  currentPath = $state(typeof window !== 'undefined' ? window.location.pathname : '/');
  currentSearch = $state(typeof window !== 'undefined' ? window.location.search : '');

  constructor() {
    if (typeof window !== 'undefined') {
      window.addEventListener('popstate', () => {
        this.handleRouteChange(window.location.pathname);
        this.currentPath = window.location.pathname;
        this.currentSearch = window.location.search;
      });

      // Intercept anchor link clicks across the app for SPA transitions
      document.addEventListener('click', (e) => {
        const target = (e.target as HTMLElement).closest('a');
        if (
          target &&
          target.href &&
          target.origin === window.location.origin &&
          !target.hasAttribute('download') &&
          target.target !== '_blank' &&
          !e.ctrlKey &&
          !e.metaKey &&
          !e.shiftKey
        ) {
          e.preventDefault();
          this.navigate(target.pathname + target.search);
        }
      });
    }
  }

  private handleRouteChange(toUrl: string) {
    if (activeBooking.isHolding) {
      const targetPath = toUrl.split('?')[0];
      const isAllowedFunnel =
        targetPath.startsWith('/flights/') ||
        targetPath === '/checkout' ||
        targetPath === '/login' ||
        targetPath === '/register';

      // If user navigates away from the active seat selection/checkout funnel, release the hold immediately
      if (!isAllowedFunnel) {
        activeBooking.releaseActiveHold();
      }
    }
  }

  navigate(to: string, replace = false) {
    if (typeof window === 'undefined') return;

    this.handleRouteChange(to);
    const previousPath = this.currentPath;

    if (replace) {
      window.history.replaceState({}, '', to);
    } else {
      window.history.pushState({}, '', to);
    }

    const url = new URL(window.location.href);
    this.currentPath = url.pathname;
    this.currentSearch = url.search;

    // Only scroll to top if actually transitioning to a different page route!
    if (previousPath !== url.pathname) {
      window.scrollTo({ top: 0, behavior: 'instant' });
    }
  }

  getQueryParams(): Record<string, string> {
    if (typeof window === 'undefined') return {};
    const params = new URLSearchParams(this.currentSearch);
    const result: Record<string, string> = {};
    params.forEach((val, key) => {
      result[key] = val;
    });
    return result;
  }

  match(pattern: string): { matched: boolean; params: Record<string, string> } {
    const patternParts = pattern.split('/').filter(Boolean);
    const currentParts = this.currentPath.split('/').filter(Boolean);

    if (patternParts.length !== currentParts.length) {
      return { matched: false, params: {} };
    }

    const params: Record<string, string> = {};
    for (let i = 0; i < patternParts.length; i++) {
      if (patternParts[i].startsWith(':')) {
        const paramName = patternParts[i].slice(1);
        params[paramName] = currentParts[i];
      } else if (patternParts[i] !== currentParts[i]) {
        return { matched: false, params: {} };
      }
    }

    return { matched: true, params };
  }
}

export const router = new RouterState();
