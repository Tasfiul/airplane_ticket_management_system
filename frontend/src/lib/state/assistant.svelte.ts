import { assistantApi } from '../api/assistant';
import type {
  AssistantHistoryItem,
  PendingPurchasePublic,
} from '../types/assistant';
import type { BookingResponse } from '../types/booking';
import type { Flight } from '../types/flight';
import { activeBooking } from './booking.svelte';

const SESSION_STORAGE_KEY = 'skypal_assistant_session_id';

class AssistantState {
  isOpen = $state(false);
  sessionId = $state<string | null>(null);
  messages = $state<AssistantHistoryItem[]>([]);
  pendingPurchase = $state<PendingPurchasePublic | null>(null);
  confirmedBooking = $state<BookingResponse | null>(null);
  flightsSuggested = $state<Flight[]>([]);

  isSending = $state(false);
  isConfirming = $state(false);
  isCancellingHold = $state(false);
  errorMessage = $state<string | null>(null);
  holdSecondsRemaining = $state(0);

  private timerInterval: ReturnType<typeof setInterval> | null = null;
  private hasHydratedSession = false;
  private sessionEpoch = 0;

  constructor() {
    if (typeof window !== 'undefined') {
      try {
        const savedSid = sessionStorage.getItem(SESSION_STORAGE_KEY);
        if (savedSid) {
          this.sessionId = savedSid;
        }
      } catch {}
    }
  }

  open() {
    this.isOpen = true;
  }

  close() {
    this.isOpen = false;
  }

  toggle() {
    this.isOpen = !this.isOpen;
  }

  private persistSessionId(sid: string | null) {
    this.sessionId = sid;
    if (typeof window === 'undefined') return;
    try {
      if (sid) {
        sessionStorage.setItem(SESSION_STORAGE_KEY, sid);
      } else {
        sessionStorage.removeItem(SESSION_STORAGE_KEY);
      }
    } catch {}
  }

  private syncHoldTimer() {
    if (this.timerInterval) {
      clearInterval(this.timerInterval);
      this.timerInterval = null;
    }

    const draft = this.pendingPurchase;
    if (!draft || draft.status !== 'AWAITING_CONFIRMATION') {
      this.holdSecondsRemaining = 0;
      return;
    }

    const updateRemaining = () => {
      const expiresMs = new Date(draft.expires_at).getTime();
      const diff = Math.max(0, Math.floor((expiresMs - Date.now()) / 1000));
      this.holdSecondsRemaining = diff;
      if (diff <= 0 && this.pendingPurchase) {
        this.pendingPurchase = { ...this.pendingPurchase, status: 'EXPIRED' };
        if (this.timerInterval) {
          clearInterval(this.timerInterval);
          this.timerInterval = null;
        }
      }
    };

    updateRemaining();
    this.timerInterval = setInterval(updateRemaining, 1000);
  }

  async hydrateIfNeeded() {
    if (this.hasHydratedSession || !this.sessionId) return;
    this.hasHydratedSession = true;
    try {
      const res = await assistantApi.getSession(this.sessionId);
      this.messages = res.messages || [];
      this.pendingPurchase = res.pending_purchase;
      this.confirmedBooking = res.last_confirmed_booking;
      this.flightsSuggested = res.flights_suggested || [];
      this.syncHoldTimer();
    } catch {
      // Session expired or belongs to a different account
      this.persistSessionId(null);
      this.messages = [];
      this.pendingPurchase = null;
      this.confirmedBooking = null;
      this.flightsSuggested = [];
      this.syncHoldTimer();
    }
  }

  async sendMessage(rawText: string): Promise<boolean> {
    const message = rawText.trim();
    if (!message || this.isSending) return false;

    const epoch = this.sessionEpoch;
    this.errorMessage = null;
    this.isSending = true;

    const optimisticMsg: AssistantHistoryItem = {
      role: 'user',
      content: message,
      created_at: new Date().toISOString(),
    };
    this.messages = [...this.messages, optimisticMsg];

    try {
      const res = await assistantApi.chat({
        session_id: this.sessionId,
        message,
      });
      if (epoch !== this.sessionEpoch) {
        return false;
      }
      this.persistSessionId(res.session_id);
      this.hasHydratedSession = true;
      this.messages = [
        ...this.messages,
        {
          role: 'assistant',
          content: res.reply,
          created_at: new Date().toISOString(),
        },
      ];
      this.pendingPurchase = res.pending_purchase;
      if (res.flights_suggested?.length) {
        this.flightsSuggested = res.flights_suggested;
      }
      if (res.confirmed_booking) {
        this.confirmedBooking = res.confirmed_booking;
        activeBooking.setConfirmedBooking(res.confirmed_booking);
      }
      this.syncHoldTimer();
      return true;
    } catch (err: any) {
      if (epoch !== this.sessionEpoch) {
        return false;
      }
      // Remove optimistic user turn if backend rejected request before persisting
      this.messages = this.messages.slice(0, -1);
      this.errorMessage = err?.message || 'Unable to reach Booking Assistant.';
      return false;
    } finally {
      this.isSending = false;
    }
  }

  async confirmPendingPurchase() {
    if (!this.sessionId || !this.pendingPurchase || this.isConfirming) return;

    this.errorMessage = null;
    this.isConfirming = true;
    try {
      const booking = await assistantApi.confirmPurchase({
        session_id: this.sessionId,
        confirmation_id: this.pendingPurchase.confirmation_id,
      });
      this.pendingPurchase = null;
      this.confirmedBooking = booking;
      this.syncHoldTimer();
      activeBooking.setConfirmedBooking(booking);
      this.messages = [
        ...this.messages,
        {
          role: 'assistant',
          content: `Booking confirmed. PNR Reference: ${booking.booking_code}. Total paid: $${booking.total_amount}.`,
          created_at: new Date().toISOString(),
        },
      ];
    } catch (err: any) {
      this.errorMessage = err?.message || 'Could not confirm ticket purchase.';
      if (err?.status === 409) {
        await this.refreshSession();
      }
    } finally {
      this.isConfirming = false;
    }
  }

  async cancelActiveHold() {
    if (!this.sessionId || !this.pendingPurchase || this.isCancellingHold) return;

    this.errorMessage = null;
    this.isCancellingHold = true;
    try {
      await assistantApi.cancelHold({
        session_id: this.sessionId,
        confirmation_id: this.pendingPurchase.confirmation_id,
      });
      this.pendingPurchase = null;
      this.syncHoldTimer();
      this.messages = [
        ...this.messages,
        {
          role: 'assistant',
          content: 'Released your held seats back to available inventory.',
          created_at: new Date().toISOString(),
        },
      ];
    } catch (err: any) {
      this.errorMessage = err?.message || 'Failed to release seat hold.';
    } finally {
      this.isCancellingHold = false;
    }
  }

  private async refreshSession() {
    if (!this.sessionId) return;
    try {
      const res = await assistantApi.getSession(this.sessionId);
      this.pendingPurchase = res.pending_purchase;
      this.syncHoldTimer();
    } catch {}
  }

  async startNewSession() {
    const oldSid = this.sessionId;
    this.clearLocalState();
    if (oldSid) {
      try {
        await assistantApi.deleteSession(oldSid);
      } catch {}
    }
  }

  clearLocalState() {
    this.sessionEpoch += 1;
    if (this.timerInterval) {
      clearInterval(this.timerInterval);
      this.timerInterval = null;
    }
    this.persistSessionId(null);
    this.hasHydratedSession = false;
    this.messages = [];
    this.pendingPurchase = null;
    this.confirmedBooking = null;
    this.flightsSuggested = [];
    this.errorMessage = null;
    this.holdSecondsRemaining = 0;
  }
}

export const assistantState = new AssistantState();
