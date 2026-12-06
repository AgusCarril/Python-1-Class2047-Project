import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from finance import FinanceManager, PersistenceError, SQLitePersistence
from models import Account, AccountType, Category, EXPENSE_CATEGORIES, Transaction, TransactionType, User


class FailingPersistence:
    def load(self):
        return {}

    def save(self, data):
        raise PersistenceError("simulated disk failure")


class FinanceManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "fintrack.db"
        self.manager = FinanceManager(SQLitePersistence(self.db_path))

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_user(self, email="ana@example.com"):
        user = User(0, "Ana", email, User.hash_password("secure-pass-123"))
        return self.manager.register_user(user)

    def test_password_is_salted_and_verified(self):
        first = User.hash_password("secure-pass-123")
        second = User.hash_password("secure-pass-123")
        user = User(1, "Ana", "ana@example.com", first)
        self.assertNotEqual(first, second)
        self.assertTrue(user.verify_password("secure-pass-123"))
        self.assertFalse(user.verify_password("wrong-password"))

    def test_register_creates_user_account_and_expense_budgets(self):
        user = self.create_user()
        self.assertEqual(user.id, 1)
        self.assertEqual(len(self.manager.accounts), 1)
        self.assertEqual(self.manager.accounts[0].account_type, AccountType.CHECKING)
        self.assertEqual(self.manager.account_owners[self.manager.accounts[0].account_id], user.id)
        self.assertEqual(len(self.manager.budgets[user.id]), len(EXPENSE_CATEGORIES))

    def test_account_validates_and_updates_balance(self):
        account = Account(1, "Checking", AccountType.CHECKING)
        for amount in (0, -5, float("inf"), float("nan")):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                account.deposit(amount)
        account.deposit(25)
        account.withdraw(7)
        self.assertEqual(account.get_balance(), 18)

    def test_transactions_update_balance_summary_and_budget_spending(self):
        user = self.create_user()
        account_id = self.manager.get_account_for_user(user.id).account_id
        self.manager.add_transaction(Transaction(0, 2000, TransactionType.INCOME, Category.SALARY, account_id, "Pago", date(2026, 12, 1)))
        self.manager.add_transaction(Transaction(0, 85.5, TransactionType.EXPENSE, Category.FOOD, account_id, "Supermercado", date(2026, 12, 2)))
        summary = self.manager.get_summary(user.id, "2026-12")
        budget = next(item for item in self.manager.get_budgets(user.id, "2026-12") if item["category"] == Category.FOOD.value)
        self.assertEqual(summary["income"], 2000)
        self.assertEqual(summary["expense"], 85.5)
        self.assertEqual(summary["balance"], 1914.5)
        self.assertEqual(summary["expense_by_category"][0]["category"], Category.FOOD.value)
        self.assertEqual(budget["spent"], 85.5)
        self.assertEqual(self.manager.get_total_balance(user.id), 1914.5)

    def test_transactions_survive_reload_from_relational_sqlite(self):
        user = self.create_user()
        account_id = self.manager.get_account_for_user(user.id).account_id
        self.manager.add_transaction(Transaction(0, 50, TransactionType.INCOME, Category.SALARY, account_id, "Pago", date(2026, 12, 3)))
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        self.assertEqual(reloaded.get_user_by_email(user.email).id, user.id)
        self.assertEqual(reloaded.get_total_balance(user.id), 50)
        self.assertEqual(reloaded.get_transactions_for_user(user.id, "2026-12")[0].description, "Pago")

    def test_existing_relational_database_is_migrated(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        password_hash = User.hash_password("secure-pass-123")
        connection = sqlite3.connect(legacy_path)
        try:
            connection.executescript("""
                CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE transactions(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
                    kind TEXT NOT NULL, amount REAL NOT NULL, category TEXT NOT NULL,
                    description TEXT NOT NULL, occurred_on TEXT NOT NULL);
                CREATE TABLE budgets(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
                    category TEXT NOT NULL, monthly_limit REAL NOT NULL, UNIQUE(user_id,category));
            """)
            connection.execute("INSERT INTO users VALUES(?,?,?,?,?)", (1, "Ana", "ana@example.com", password_hash, "2026-12-01"))
            connection.execute("INSERT INTO transactions VALUES(?,?,?,?,?,?,?)", (1, 1, "income", 30, "Salario", "Pago", "2026-12-01"))
            connection.commit()
        finally:
            connection.close()
        migrated = FinanceManager(SQLitePersistence(legacy_path))
        self.assertEqual(migrated.get_total_balance(1), 30)
        self.assertEqual(len(migrated.get_transactions_for_user(1)), 1)


    def test_user_cannot_read_or_delete_another_users_transaction(self):
        first = self.create_user()
        second = self.create_user("luz@example.com")
        account_id = self.manager.get_account_for_user(first.id).account_id
        item = self.manager.add_transaction(Transaction(0, 30, TransactionType.EXPENSE, Category.FOOD, account_id))
        self.assertEqual(self.manager.get_transactions_for_user(second.id), [])
        self.assertFalse(self.manager.delete_transaction(item.transaction_id, second.id))
        self.assertEqual(len(self.manager.get_transactions_for_user(first.id)), 1)

    def test_invalid_month_and_wrong_category_are_rejected(self):
        user = self.create_user()
        with self.assertRaisesRegex(ValueError, "AAAA-MM"):
            self.manager.get_summary(user.id, "2026-99")
        account_id = self.manager.get_account_for_user(user.id).account_id
        with self.assertRaisesRegex(ValueError, "no corresponde"):
            self.manager.add_transaction(Transaction(0, 10, TransactionType.INCOME, Category.FOOD, account_id))

    def test_budget_changes_survive_reload(self):
        user = self.create_user()
        saved = self.manager.save_budget(user.id, Category.FOOD, 725)
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        budget = next(item for item in reloaded.get_budgets(user.id) if item["category"] == Category.FOOD.value)
        self.assertEqual(saved["monthly_limit"], 725)
        self.assertEqual(budget["monthly_limit"], 725)

    def test_concurrent_transactions_keep_unique_ids_and_balances_consistent(self):
        user = self.create_user()
        account_id = self.manager.get_account_for_user(user.id).account_id
        def add_income(index):
            item = Transaction(0, 1, TransactionType.INCOME, Category.SALARY, account_id, str(index), date(2026, 12, 3))
            return self.manager.add_transaction(item).transaction_id
        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(add_income, range(40)))
        self.assertEqual(len(set(ids)), 40)
        self.assertEqual(self.manager.get_total_balance(user.id), 40)
        self.assertEqual(len(FinanceManager(SQLitePersistence(self.db_path)).get_transactions_for_user(user.id)), 40)

    def test_custom_categories_are_user_scoped_and_persisted(self):
        ana = self.create_user()
        luz = self.create_user("luz@example.com")
        self.manager.add_category(ana.id, "expense", "Mascotas")
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        self.assertIn("Mascotas", reloaded.get_categories(ana.id)["expense"])
        self.assertNotIn("Mascotas", reloaded.get_categories(luz.id)["expense"])
        with self.assertRaisesRegex(ValueError, "Ya existe"):
            reloaded.add_category(ana.id, "expense", "mascotas")
        self.assertTrue(reloaded.delete_category(ana.id, "expense", "Mascotas"))
        self.assertNotIn("Mascotas", FinanceManager(SQLitePersistence(self.db_path)).get_categories(ana.id)["expense"])

    def test_custom_categories_can_be_used_but_not_removed_while_in_use(self):
        user = self.create_user()
        self.manager.add_category(user.id, "expense", "Mascotas")
        account_id = self.manager.get_account_for_user(user.id).account_id
        item = self.manager.add_transaction(Transaction(0, 42, TransactionType.EXPENSE, "Mascotas", account_id))
        self.assertEqual(item.category, "Mascotas")
        with self.assertRaisesRegex(ValueError, "movimientos"):
            self.manager.delete_category(user.id, "expense", "Mascotas")
        self.assertEqual(self.manager.get_summary(user.id)["expense"], 42)

    def test_edit_transaction_updates_cash_flow_and_persists(self):
        user = self.create_user()
        account_id = self.manager.get_account_for_user(user.id).account_id
        original = self.manager.add_transaction(Transaction(0, 100, TransactionType.EXPENSE, Category.FOOD, account_id, "Compra", date(2026, 12, 1)))
        updated = Transaction(original.transaction_id, 60, TransactionType.INCOME, Category.SALARY, account_id, "Reembolso", date(2026, 12, 3))
        saved = self.manager.update_transaction(original.transaction_id, user.id, updated)
        self.assertEqual(saved.description, "Reembolso")
        self.assertEqual(self.manager.get_total_balance(user.id), 60)
        self.assertEqual(self.manager.get_summary(user.id, "2026-12")["income"], 60)
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        self.assertEqual(reloaded.get_transactions_for_user(user.id, "2026-12")[0].description, "Reembolso")
        self.assertIsNone(reloaded.update_transaction(original.transaction_id, user.id + 1, updated))

    def test_profile_update_validates_and_normalizes_values(self):
        user = self.create_user()
        user.update_profile("  Ana María  ", "ANA@EXAMPLE.COM")
        self.assertEqual(user.username, "Ana María")
        self.assertEqual(user.email, "ana@example.com")
        with self.assertRaises(ValueError):
            user.update_profile(username="  ")

    def test_failed_persistence_rolls_back_registration(self):
        manager = FinanceManager(FailingPersistence())
        with self.assertRaises(PersistenceError):
            manager.register_user(User(0, "Ana", "ana@example.com", User.hash_password("secure-pass-123")))
        self.assertEqual(manager.users, [])
        self.assertEqual(manager.accounts, [])


if __name__ == "__main__":
    unittest.main()

