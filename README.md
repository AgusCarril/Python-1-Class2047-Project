# FinTrack Pro

Aplicación de finanzas personales para COP 2047. Interfaz en Angular y API en Python/FastAPI. Los usuarios, cuentas, movimientos y presupuestos se guardan en SQLite.

## Requisitos
- Python 3.11 o superior
- Node.js 22.22.3 o superior y npm

## Iniciar el backend
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```
La API queda en `http://localhost:8000` y su documentación interactiva en `http://localhost:8000/docs`. SQLite crea `backend/fintrack.db` automáticamente.

Para despliegues, configura `FINTRACK_SECRET` con una clave aleatoria privada. `FINTRACK_DB` cambia la ruta de la base y `FRONTEND_ORIGINS` admite orígenes separados por coma.

## Iniciar Angular
En otra terminal:
```powershell
cd frontend
npm install
npm start
```
Abre `http://localhost:4200` y crea una cuenta en la pantalla inicial.

## Clases y estructura
`backend/models.py` contiene `User`, `Account`, `Transaction` y las enumeraciones `AccountType`, `TransactionType` y `Category`. `backend/finance.py` contiene `FinanceManager`, la interfaz `IPersistence` y su implementación `SQLitePersistence`, que guarda los datos en tablas SQLite. `backend/main.py` conecta las clases con la API; el frontend conserva sus endpoints actuales.

## Pruebas
Desde la carpeta raíz del proyecto:
```powershell
py -m unittest discover -s backend -p "test_finance.py" -v
```
Las pruebas cubren validación de importes, registro, contraseñas, balances, resúmenes, presupuestos, aislamiento de datos, concurrencia y migración desde la base relacional anterior.


