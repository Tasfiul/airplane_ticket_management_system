class ThemeState {
  isDark = $state(true);

  constructor() {
    if (typeof window !== 'undefined') {
      const saved = localStorage.getItem('skypal_theme') || localStorage.getItem('skyline_theme');
      if (saved) {
        this.isDark = saved === 'dark';
      } else {
        this.isDark = !window.matchMedia('(prefers-color-scheme: light)').matches;
      }
      this.apply();
    }
  }

  toggle() {
    this.isDark = !this.isDark;
    if (typeof window !== 'undefined') {
      localStorage.setItem('skypal_theme', this.isDark ? 'dark' : 'light');
      this.apply();
    }
  }

  apply() {
    if (typeof document !== 'undefined') {
      if (this.isDark) {
        document.documentElement.classList.add('dark');
      } else {
        document.documentElement.classList.remove('dark');
      }
    }
  }
}

export const theme = new ThemeState();
