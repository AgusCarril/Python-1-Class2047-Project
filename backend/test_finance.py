import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from finance import (
    Account, AccountType, Category, EXPENSE_CATEGORIES, FinanceManager,
    PersistenceError, SQLitePersistence, Transaction, TransactionType, User,
)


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
        return self.manager.register_user(User(0, "Ana", email, User.hash_password("secure-pass-123")))

    def test_password_is_salted_and_verified(self):
        first = User.hash_password("secure-pass-123")
        second = User.hash_password("secure-pass-123")
        user = User(1, "Ana", "ana@example.com", first)
        self.assertNotEqual(first, second)
        self.assertTrue(user.verify_password("secure-pass-123"))
        self.assertFalse(user.verify_password("wrong-password"))

    def test_register_creates_checking_account_and_expense_budgets(self):
        user = self.create_user()
        self.assertEqual(user.id, 1)
        self.assertEqual(len(self.manager.accounts), 1)
        self.assertEqual(self.manager.accounts[0].account_type, AccountType.CHECKING)
        self.assertEqual(len(self.manager.budgets[str(user.id)]), len(EXPENSE_CATEGORIES))

    def test_account_rejects_non_positive_and_non_finite_amounts(self):
        account = Account(1, "Checking", AccountType.CHECKING)
        for amount in (0, -5, float("inf"), float("nan")):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                account.deposit(amount)
        account.deposit(25)
        account.withdraw(7)
        self.assertEqual(account.get_balance(), 18)

    def test_transactions_update_balance_summary_and_budget_spending(self):
        user = self.create_user()
        account_id = self.manager.accounts[0].account_id
        self.manager.add_transaction(Transaction(0, 2000, TransactionType.INCOME, Category.SALARY, account_id, "Pago", date(2026, 12, 1)), user.id)
        self.manager.add_transaction(Transaction(0, 85.5, TransactionType.EXPENSE, Category.FOOD, account_id, "Supermercado", date(2026, 12, 2)), user.id)
        summary = self.manager.get_summary(user.id, "2026-12")
        budget = next(item for item in self.manager.get_budgets(user.id, "2026-12") if item["category"] == Category.FOOD.value)
        self.assertEqual(summary["income"], 2000)
        self.assertEqual(summary["expense"], 85.5)
        self.assertEqual(summary["balance"], 1914.5)
        self.assertEqual(summary["expense_by_category"][0]["category"], Category.FOOD.value)
        self.assertEqual(budget["spent"], 85.5)
        self.assertEqual(self.manager.get_total_balance(user.id), 1914.5)

    def test_transactions_survive_reload_from_sqlite(self):
        user = self.create_user()
        account_id = self.manager.accounts[0].account_id
        self.manager.add_transaction(Transaction(0, 50, TransactionType.INCOME, Category.SALARY, account_id, "Pago", date(2026, 12, 3)), user.id)
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        self.assertEqual(reloaded.get_user_by_email(user.email).id, user.id)
        self.assertEqual(reloaded.get_total_balance(user.id), 50)
        self.assertEqual(reloaded.get_transactions(user.id, "2026-12")[0].description, "Pago")

    def test_one_user_cannot_read_or_delete_another_users_transaction(self):
        first = self.create_user()
        second = self.create_user("luz@example.com")
        account_id = next(item.account_id for item in self.manager.accounts if item.user_id == first.id)
        item = self.manager.add_transaction(Transaction(0, 30, TransactionType.EXPENSE, Category.FOOD, account_id), first.id)
        self.assertEqual(self.manager.get_transactions(second.id), [])
        self.assertFalse(self.manager.delete_transaction(item.transaction_id, second.id))
        self.assertEqual(len(self.manager.get_transactions(first.id)), 1)

    def test_invalid_month_and_wrong_transaction_category_are_rejected(self):
        user = self.create_user()
        with self.assertRaisesRegex(ValueError, "AAAA-MM"):
            self.manager.get_summary(user.id, "2026-99")
        with self.assertRaisesRegex(ValueError, "no corresponde"):
            self.manager.add_transaction(Transaction(0, 10, TransactionType.INCOME, Category.FOOD, self.manager.accounts[0].account_id), user.id)

    def test_budget_changes_survive_reload(self):
        user = self.create_user()
        saved = self.manager.save_budget(user.id, Category.FOOD, 725)
        reloaded = FinanceManager(SQLitePersistence(self.db_path))
        budget = next(item for item in reloaded.get_budgets(user.id) if item["category"] == Category.FOOD.value)
        self.assertEqual(saved["monthly_limit"], 725)
        self.assertEqual(budget["monthly_limit"], 725)

    def test_concurrent_transactions_keep_unique_ids_and_balances_consistent(self):
        user = self.create_user()
        account_id = self.manager.accounts[0].account_id
        def add_income(index):
            item = Transaction(0, 1, TransactionType.INCOME, Category.SALARY, account_id, str(index), date(2026, 12, 3))
            return self.manager.add_transaction(item, user.id).transaction_id
        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(add_income, range(40)))
        self.assertEqual(len(set(ids)), 40)
        self.assertEqual(self.manager.get_total_balance(user.id), 40)
        self.assertEqual(len(FinanceManager(SQLitePersistence(self.db_path)).get_transactions(user.id)), 40)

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


