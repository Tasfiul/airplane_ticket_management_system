import * as gremlins from 'gremlins.js';

if (typeof window !== 'undefined') {
  (window as any).gremlins = gremlins;
}

export interface ChaosConfig {
  preset: 'gentle' | 'medium' | 'spicy';
  nbActions: number;
  delayMs: number;
  species: {
    clicker: boolean;
    formFiller: boolean;
    scroller: boolean;
    typer: boolean;
    toucher: boolean;
  };
  maxErrors: number;
}

export const CHAOS_PRESETS: Record<'gentle' | 'medium' | 'spicy', { nbActions: number; delayMs: number; description: string }> = {
  gentle: {
    nbActions: 150,
    delayMs: 60,
    description: 'Safe & light (150 actions @ 60ms delay, ~9s). Zero laptop strain.',
  },
  medium: {
    nbActions: 300,
    delayMs: 40,
    description: 'Balanced chaos (300 actions @ 40ms delay, ~12s). Tests rapid clicks and inputs.',
  },
  spicy: {
    nbActions: 600,
    delayMs: 25,
    description: 'High intensity (600 actions @ 25ms delay, ~15s). Thorough UI stress test.',
  },
};

export class ChaosRunner {
  private activeHorde: any = null;
  isRunning = false;
  currentAction = 0;
  totalActions = 0;
  fps = 60;
  errorsCount = 0;
  lastActionDescription = 'Idle';

  private listeners: Array<() => void> = [];

  subscribe(listener: () => void) {
    this.listeners.push(listener);
    return () => {
      this.listeners = this.listeners.filter((l) => l !== listener);
    };
  }

  private notify() {
    this.listeners.forEach((l) => l());
  }

  async run(config: ChaosConfig): Promise<{ totalActions: number; errors: number; completed: boolean }> {
    if (typeof window === 'undefined') return { totalActions: 0, errors: 0, completed: false };
    if (this.isRunning) {
      this.stop();
      await new Promise((r) => setTimeout(r, 100));
    }

    this.isRunning = true;
    this.currentAction = 0;
    this.totalActions = config.nbActions;
    this.errorsCount = 0;
    this.lastActionDescription = 'Spawning Horde...';
    this.notify();

    // Custom Logger to capture actions and errors in real-time
    const customLogger = {
      log: (...args: any[]) => {
        const text = args.map((a) => (typeof a === 'object' ? JSON.stringify(a) : String(a))).join(' ');
        this.currentAction = Math.min(this.totalActions, this.currentAction + 1);
        this.lastActionDescription = text.replace(/gremlin\s+/, '').slice(0, 48);
        this.notify();
      },
      info: (...args: any[]) => this.log(...args),
      warn: (...args: any[]) => {
        console.warn('[Gremlin Warning]', ...args);
      },
      error: (...args: any[]) => {
        console.error('[Gremlin Caught Error]', ...args);
        this.errorsCount += 1;
        this.notify();
      },
    };

    // Configure Species with Laptop-Friendly Safeguards
    const selectedSpecies: any[] = [];

    if (config.species.clicker) {
      selectedSpecies.push(
        gremlins.species.clicker({
          // Click buttons, inputs, links, and cards; exclude emergency stop buttons
          clickTypes: ['click'],
          canClick: (element: HTMLElement) => {
            if (!element) return false;
            // Prevent gremlins from clicking the chaos modal stop buttons
            if (element.closest('[data-chaos-ignore]')) return false;
            return true;
          },
          showAction: (x: number, y: number) => {
            const dot = document.createElement('div');
            dot.style.position = 'fixed';
            dot.style.left = `${x - 12}px`;
            dot.style.top = `${y - 12}px`;
            dot.style.width = '24px';
            dot.style.height = '24px';
            dot.style.borderRadius = '50%';
            dot.style.backgroundColor = 'rgba(239, 68, 68, 0.7)'; // Red
            dot.style.border = '2px solid #b91c1c';
            dot.style.zIndex = '999999';
            dot.style.pointerEvents = 'none';
            dot.style.transition = 'all 0.4s ease-out';
            document.body.appendChild(dot);
            setTimeout(() => {
              dot.style.transform = 'scale(2)';
              dot.style.opacity = '0';
              setTimeout(() => dot.remove(), 400);
            }, 100);
          },
        })
      );
    }

    if (config.species.formFiller) {
      selectedSpecies.push(
        gremlins.species.formFiller({
          canFill: (element: HTMLElement) => {
            if (!element) return false;
            if (element.closest('[data-chaos-ignore]')) return false;
            return ['INPUT', 'SELECT', 'TEXTAREA'].includes(element.tagName);
          },
        })
      );
    }

    if (config.species.scroller) {
      selectedSpecies.push(
        gremlins.species.scroller()
      );
    }

    if (config.species.typer) {
      selectedSpecies.push(
        gremlins.species.typer()
      );
    }

    if (config.species.toucher) {
      selectedSpecies.push(
        gremlins.species.toucher({
          touchTypes: ['tap'],
          canTouch: (element: HTMLElement) => {
            if (!element) return false;
            if (element.closest('[data-chaos-ignore]')) return false;
            return true;
          },
        })
      );
    }

    // Fallback if no species selected
    if (selectedSpecies.length === 0) {
      selectedSpecies.push(gremlins.species.clicker());
    }

    // Configure Mogwais
    const selectedMogwais: any[] = [
      gremlins.mogwais.alert(),
      gremlins.mogwais.fps({
        delay: 500,
        levelSelector: (fpsVal: number) => {
          this.fps = Math.round(fpsVal);
          this.notify();
          return fpsVal < 15 ? 'warn' : 'log';
        },
      }),
      gremlins.mogwais.gizmo({
        maxErrors: config.maxErrors,
      }),
    ];

    // Configure Throttled Strategy to keep CPU low
    const strategy = gremlins.strategies.distribution({
      delay: config.delayMs,
      nb: config.nbActions,
    });

    try {
      this.activeHorde = gremlins.createHorde({
        species: selectedSpecies,
        mogwais: selectedMogwais,
        strategies: [strategy],
        logger: customLogger,
      });

      await this.activeHorde.unleash();
      const completed = this.isRunning;
      this.isRunning = false;
      this.lastActionDescription = completed ? 'Chaos Run Complete' : 'Tamed / Halted';
      this.notify();
      return { totalActions: this.currentAction, errors: this.errorsCount, completed };
    } catch (err: any) {
      console.error('[Gremlins Error]', err);
      this.isRunning = false;
      this.lastActionDescription = 'Execution Interrupted';
      this.notify();
      return { totalActions: this.currentAction, errors: this.errorsCount, completed: false };
    }
  }

  stop() {
    if (this.activeHorde) {
      try {
        this.activeHorde.stop();
      } catch {}
      this.activeHorde = null;
    }
    this.isRunning = false;
    this.lastActionDescription = 'Horde Tamed';
    this.notify();
  }
}

export const chaosRunner = new ChaosRunner();
