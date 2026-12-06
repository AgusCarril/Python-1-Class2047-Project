import { CommonModule, CurrencyPipe, DatePipe } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

interface User { id: number; name: string; email: string; }
interface Transaction { id: number; kind: 'income' | 'expense'; amount: number; category: string; description: string; occurred_on: string; }
interface Budget { category: string; monthly_limit: number; spent: number; }
interface Summary { month: string; income: number; expense: number; balance: number; expense_by_category: { category: string; amount: number }[]; }
type CategoryKind = 'income' | 'expense';
type Categories = Record<CategoryKind, string[]>;

function localDate(): string {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return now.getFullYear() + '-' + month + '-' + day;
}

@Component({
  selector: 'app-root', standalone: true, imports: [CommonModule, FormsModule, CurrencyPipe, DatePipe],
  templateUrl: './app.html', styleUrl: './app.css'
})
export class AppComponent {
  private readonly http = inject(HttpClient);
  private readonly api = 'http://localhost:8000/api';
  readonly user = signal<User | null>(null);
  readonly token = signal(localStorage.getItem('fintrack_token'));
  readonly transactions = signal<Transaction[]>([]);
  readonly budgets = signal<Budget[]>([]);
  readonly summary = signal<Summary | null>(null);
  readonly categories = signal<Categories>({ income: [], expense: [] });
  readonly builtInCategories: Categories = {
    expense: ['Vivienda', 'Comida', 'Transporte', 'Servicios', 'Salud', 'Ocio', 'Educación', 'Otros'],
    income: ['Salario', 'Freelance', 'Regalo', 'Inversiones', 'Otros']
  };
  readonly page = signal<'overview' | 'transactions' | 'budgets'>('overview');
  readonly showForm = signal(false);
  readonly editingTransactionId = signal<number | null>(null);
  readonly registerMode = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly month = signal(localDate().slice(0, 7));
  readonly filter = signal('all');
  readonly visibleTransactions = computed(() => this.transactions().filter(t => this.filter() === 'all' || t.kind === this.filter()));
  readonly maxCategorySpend = computed(() => Math.max(1, ...(this.summary()?.expense_by_category.map(x => x.amount) ?? [1])));
  readonly form = { kind: 'expense' as CategoryKind, amount: 0, category: '', description: '', occurred_on: localDate() };
  readonly authForm = { name: '', email: '', password: '' };
  readonly categoryDraft = { kind: 'expense' as CategoryKind, name: '' };
  readonly budgetDraft: Record<string, number> = {};

  constructor() {
    this.http.get<Categories>(`${this.api}/categories`).subscribe({ next: value => this.categories.set(value) });
    if (this.token()) this.loadUser();
  }

  private headers() { return { Authorization: `Bearer ${this.token()}` }; }

  private loadUser() {
    this.http.get<User>(`${this.api}/auth/me`, { headers: this.headers() }).subscribe({
      next: user => { this.user.set(user); this.refresh(); }, error: () => this.logout()
    });
  }

  private refresh() {
    const m = this.month();
    this.refreshCategories();
    this.http.get<Summary>(`${this.api}/summary?month=${m}`, { headers: this.headers() }).subscribe({ next: x => this.summary.set(x), error: e => this.showError(e) });
    this.http.get<Transaction[]>(`${this.api}/transactions?month=${m}`, { headers: this.headers() }).subscribe({ next: x => this.transactions.set(x), error: e => this.showError(e) });
    this.http.get<Budget[]>(`${this.api}/budgets?month=${m}`, { headers: this.headers() }).subscribe({ next: items => { this.budgets.set(items); for (const b of items) this.budgetDraft[b.category] = b.monthly_limit; }, error: e => this.showError(e) });
  }

  private refreshCategories() {
    this.http.get<Categories>(`${this.api}/user/categories`, { headers: this.headers() }).subscribe({ next: value => this.categories.set(value), error: e => this.showError(e) });
  }

  authenticate() {
    this.error.set(''); this.busy.set(true);
    const mode = this.registerMode() ? 'register' : 'login';
    this.http.post<{ access_token: string; user: User }>(`${this.api}/auth/${mode}`, this.authForm).subscribe({
      next: result => { this.token.set(result.access_token); localStorage.setItem('fintrack_token', result.access_token); this.user.set(result.user); this.busy.set(false); this.refresh(); },
      error: e => { this.showError(e); this.busy.set(false); }
    });
  }

  logout() {
    localStorage.removeItem('fintrack_token'); this.token.set(null); this.user.set(null);
    this.transactions.set([]); this.summary.set(null); this.budgets.set([]);
    this.categories.set({ income: [], expense: [] });
  }

  selectMonth(value: string) { if (value) { this.month.set(value); this.refresh(); } }

  openForm() {
    this.error.set(''); this.editingTransactionId.set(null); this.form.kind = 'expense'; this.form.amount = 0;
    this.form.description = ''; this.form.occurred_on = localDate();
    this.form.category = this.categories().expense[0] ?? ''; this.showForm.set(true);
  }

  editTransaction(transaction: Transaction) {
    this.error.set(''); this.editingTransactionId.set(transaction.id); this.form.kind = transaction.kind;
    this.form.amount = transaction.amount; this.form.category = transaction.category;
    this.form.description = transaction.description; this.form.occurred_on = transaction.occurred_on;
    this.showForm.set(true);
  }

  closeForm() { this.showForm.set(false); this.editingTransactionId.set(null); }
  categoryOptions() { return this.categories()[this.form.kind]; }
  isBuiltInCategory(kind: CategoryKind, name: string) { return this.builtInCategories[kind].includes(name); }
  changeKind(kind: CategoryKind) { this.form.kind = kind; this.form.category = this.categories()[kind][0] ?? ''; }

  saveTransaction() {
    this.error.set(''); this.busy.set(true);
    const id = this.editingTransactionId();
    const request = id
      ? this.http.put(`${this.api}/transactions/${id}`, this.form, { headers: this.headers() })
      : this.http.post(`${this.api}/transactions`, this.form, { headers: this.headers() });
    request.subscribe({ next: () => { this.closeForm(); this.busy.set(false); this.refresh(); }, error: e => { this.showError(e); this.busy.set(false); } });
  }

  removeTransaction(id: number) {
    if (!confirm('¿Eliminar este movimiento?')) return;
    this.http.delete(`${this.api}/transactions/${id}`, { headers: this.headers() }).subscribe({ next: () => this.refresh(), error: e => this.showError(e) });
  }

  addCategory() {
    this.error.set(''); this.busy.set(true);
    this.http.post(`${this.api}/user/categories`, this.categoryDraft, { headers: this.headers() }).subscribe({
      next: () => { this.categoryDraft.name = ''; this.busy.set(false); this.refresh(); },
      error: e => { this.showError(e); this.busy.set(false); }
    });
  }

  removeCategory(kind: CategoryKind, name: string) {
    const path = `${this.api}/user/categories/${kind}/${encodeURIComponent(name)}`;
    this.http.delete(path, { headers: this.headers() }).subscribe({ next: () => this.refresh(), error: e => this.showError(e) });
  }

  saveBudget(budget: Budget) {
    this.http.put(`${this.api}/budgets`, { category: budget.category, monthly_limit: this.budgetDraft[budget.category] }, { headers: this.headers() }).subscribe({ next: () => this.refresh(), error: e => this.showError(e) });
  }

  private showError(error: HttpErrorResponse) {
    this.error.set(typeof error.error?.detail === 'string' ? error.error.detail : 'No pudimos conectar con el servidor. Comprueba que el backend esté iniciado.');
  }

  monthLabel() { return new Date(`${this.month()}-02T12:00:00`).toLocaleDateString('es', { month: 'long', year: 'numeric' }); }
  percent(value: number) { return Math.min(100, Math.round(value * 100)); }
  trackById(_: number, item: Transaction) { return item.id; }
}

